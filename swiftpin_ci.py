"""Which Package.resolved will a checkout of HEAD contain? Python 3.10+, Git."""

import argparse
import json
import os
import re
import stat
import subprocess
import sys
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

MAX_BYTES = 4 * 1024 * 1024
LOCK = "Package.resolved"
SHARED = "xcshareddata/swiftpm/" + LOCK
SUFFIX = {
    "workspace": SHARED,
    "project": "project.xcworkspace/" + SHARED,
    "package": LOCK,
    "file": "",
}


class Error(Exception):
    pass


def expected(kind, path):
    if os.name == "nt":
        path = path.replace("\\", "/")
    if not path or "\\" in path or ":" in path or path.startswith("/") or not path.isprintable():
        raise Error("Use printable, repository-relative paths with / separators.")
    parts = [p for p in path.split("/") if p not in ("", ".")]
    if any(p == ".." or p.casefold() == ".git" or p.endswith((".", " ")) for p in parts):
        raise Error("Use paths inside the work tree without .. or .git components.")
    ending = {"workspace": ".xcworkspace", "project": ".xcodeproj", "file": LOCK}
    if kind in ending and (not parts or not parts[-1].endswith(ending[kind])):
        raise Error(f"--{kind} expects a path ending in {ending[kind]}.")
    if kind == "file" and parts[-1] != LOCK:
        raise Error("--file expects the exact basename Package.resolved.")
    return "/".join(parts + ([SUFFIX[kind]] if SUFFIX[kind] else []))


def unique_object(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError
    return obj


def string(s, optional=False):
    if optional and s is None:
        return None
    if not isinstance(s, str) or not s or not s.isprintable():
        raise ValueError
    return s


def reject(value):
    raise ValueError


@dataclass(frozen=True)
class Pin:
    source: tuple
    version: str | None
    branch: str | None
    revision: str | None


def parse(raw):
    doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_object, parse_constant=reject)
    version = doc["version"]
    if type(version) is not int or version not in (1, 2, 3):
        raise ValueError
    rows = doc["object"]["pins"] if version == 1 else doc["pins"]
    if not isinstance(rows, list):
        raise TypeError
    pins = {}
    for row in rows:
        state = row["state"]
        if version == 1:
            url = string(row["repositoryURL"])
            # SwiftPM v1's optional package display name is not its identity.
            name = url.rstrip("/").split("/")[-1].lower().removesuffix(".git")
            source = ("localSourceControl" if url.startswith("/") else "remoteSourceControl", url, None)
        else:
            name = string(row["identity"]).lower()
            kind = row["kind"]
            if kind not in ("localSourceControl", "remoteSourceControl", "registry"):
                raise ValueError
            location = row["location"]
            if kind != "registry" or location != "":
                string(location)
            source = (kind, location, string(row.get("originalLocation"), optional=True))
        if not name or name in pins:
            raise ValueError
        release = string(state.get("version"), optional=True)
        branch = string(state.get("branch"), optional=True)
        revision = string(state.get("revision"), optional=version != 1)
        if (release and branch) or (not release and not revision):
            raise ValueError
        pins[name] = Pin(source, release, branch, revision)
    origin = string(doc.get("originHash"), optional=True) if version == 3 else None
    return version, origin, pins


@dataclass
class Snapshot:
    status: str
    version: int | None = None
    origin: str | None = None
    pins: dict | None = None

    def summary(self):
        row = {"status": self.status}
        if self.pins is not None:
            row.update(schema=self.version, pins=len(self.pins))
        return row


def read(raw):
    if len(raw) > MAX_BYTES:
        return Snapshot("too-large")
    try:
        return Snapshot("ok", *parse(raw))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return Snapshot("unreadable-format")


def disk(root, path):
    current = root
    try:
        for part in path.split("/"):
            current /= part
            info = current.lstat()
            if (
                stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                return Snapshot("link")
        if not stat.S_ISREG(info.st_mode):
            return Snapshot("non-file")
        with current.open("rb") as f:
            return read(f.read(MAX_BYTES + 1))
    except (FileNotFoundError, NotADirectoryError):
        return Snapshot("missing")
    except OSError:
        return Snapshot("cannot-read")


def folded(path):
    return unicodedata.normalize("NFC", path).casefold()


class Checkout:
    def __init__(self, root, head_only):
        self.root = Path(root).resolve(strict=True)
        top = self.git("rev-parse", "--show-toplevel").removesuffix(b"\n")
        if not self.root.samefile(os.fsdecode(top)):
            raise Error("Point --repo at the root of a Git work tree.")
        self.head = self.git("rev-parse", "--verify", "HEAD^{commit}").strip().decode("ascii")
        self.tree = self.locks("ls-tree", "-rz", self.head)
        self.index = {} if head_only else self.locks("ls-files", "--stage", "-z")
        self.cache = {}

    def git(self, *args, allowed=(0,), data=None):
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
            cwd=self.root,
            check=False,
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=dict(
                os.environ,
                GIT_NO_LAZY_FETCH="1",
                GIT_NO_REPLACE_OBJECTS="1",
                GIT_TERMINAL_PROMPT="0",
                GIT_LITERAL_PATHSPECS="0",
            ),
            timeout=30,
        )
        if result.returncode not in allowed:
            raise Error(f"git {args[0]} failed. Check the work-tree root, HEAD and local Git objects.")
        return result.stdout

    def locks(self, *args):
        found = {}
        for record in self.git(*args).split(b"\0"):
            if not record:
                continue
            header, name = record.split(b"\t", 1)
            if name.rsplit(b"/", 1)[-1].lower() != b"package.resolved":
                continue
            path = name.decode("utf-8", errors="surrogateescape")
            mode, second, third = header.decode("ascii").split()
            if args[0] == "ls-files":
                found[path] = ("conflict", "") if third != "0" else (mode, second)
            else:
                found[path] = (mode, third)
        return found

    def snapshot(self, files, path):
        if path not in files:
            return Snapshot("missing")
        mode, oid = files[path]
        if mode == "conflict":
            return Snapshot("conflict")
        if mode not in ("100644", "100755"):
            return Snapshot("link" if mode == "120000" else "non-file")
        if oid not in self.cache:
            if int(self.git("cat-file", "-s", oid)) > MAX_BYTES:
                self.cache[oid] = Snapshot("too-large")
            else:
                self.cache[oid] = read(self.git("cat-file", "blob", oid))
        return self.cache[oid]

    def ignored(self, path):
        out = self.git(
            "check-ignore", "-v", "-z", "--stdin", data=path.encode("utf-8") + b"\0", allowed=(0, 1)
        )
        if out:
            source, number, rule, _ = out.rstrip(b"\0").split(b"\0")
            if not rule.startswith(b"!"):
                label = "external excludes"
                if source == b".gitignore" or (
                    source.endswith(b"/.gitignore")
                    and not source.startswith(b"/")
                    and b":" not in source
                ):
                    label = source.decode("utf-8", errors="replace")
                return {"file": label, "line": int(number)}
        return None


def changes(old, new):
    if old.pins is None or new.pins is None:
        return None
    a, b = old.pins, new.pins
    diff = {
        "added": len(b.keys() - a.keys()),
        "removed": len(a.keys() - b.keys()),
        "changed": sum(a[k] != b[k] for k in a.keys() & b.keys()),
        "schema_changed": old.version != new.version,
        "origin_changed": old.origin != new.origin,
    }
    return diff if any(diff.values()) else None


def inspect(repo, path, head_only):
    head = repo.snapshot(repo.tree, path)
    result = {"path": path, "head": head.summary(), "findings": []}
    issues = result["findings"]
    if head.status != "ok":
        issues.append("head-" + head.status)
    if head.status == "missing":
        similar = sorted(k for k in repo.tree if folded(k) == folded(path))
        if similar:
            result["spelling_candidates"] = similar
            issues.append("different-spelling")
    if head_only:
        return result, head
    index = repo.snapshot(repo.index, path)
    local = disk(repo.root, path)
    result.update(index=index.summary(), local=local.summary())
    if index.status == "missing" and head.status != "missing":
        issues.append("staged-deletion")
    if index.status == "ok" and head.status == "missing":
        issues.append("staged-only")
    if index.status not in ("missing", "ok"):
        issues.append("index-" + index.status)
    if local.status == "missing" and index.status == "ok":
        issues.append("local-missing")
    if local.status not in ("ok", "missing"):
        issues.append("local-" + local.status)
    if index.status == "missing" and local.status == "ok":
        ignored = repo.ignored(path)
        if ignored:
            result["ignored_by"] = ignored
            issues.append("ignored")
        else:
            issues.append("untracked")
    for title, baseline, current in (("staged", head, index), ("unstaged", index, local)):
        diff = changes(baseline, current)
        if diff:
            result[title] = diff
            issues.append(title + "-change")
    return result, head


def alignment(checked):
    groups = defaultdict(dict)
    for path, head in checked.items():
        for name, pin in (head.pins or {}).items():
            groups[name][path] = pin
    differences = []
    shared = 0
    for name, by_path in sorted(groups.items()):
        if len(by_path) < 2:
            continue
        shared += 1
        fields = [
            k
            for k in ("source", "version", "branch", "revision")
            if len({getattr(pin, k) for pin in by_path.values()}) > 1
        ]
        if fields:
            variants = defaultdict(list)
            for path, pin in by_path.items():
                variants[pin].append(path)
            differences.append(
                {
                    "identity": name if re.fullmatch(r"[\w.-]{1,180}", name, re.ASCII) else "<redacted>",
                    "fields": fields,
                    "groups": list(variants.values()),
                }
            )
    return {"shared": shared, "differences": differences}


def audit(root, paths, *, head_only=False, align=False):
    selected = list(dict.fromkeys(expected("file", path) for path in paths))
    if not 1 <= len(selected) <= 64:
        raise Error("Select 1 to 64 distinct lockfiles.")
    if align and len(selected) < 2:
        raise Error("--align needs at least two distinct lockfiles.")
    repo = Checkout(root, head_only)
    rows = []
    checked = {}
    for path in selected:
        row, head = inspect(repo, path, head_only)
        rows.append(row)
        checked[path] = head
    report = {"head": repo.head, "checks": rows, "ok": all(not r["findings"] for r in rows)}
    if any(s.status == "missing" for s in checked.values()):
        report["other_committed_paths"] = sorted(set(repo.tree) - set(checked))
    if align:
        report["alignment"] = alignment(checked)
        if report["alignment"]["differences"]:
            report["ok"] = False
    return report


HINTS = {
    "head-missing": "A checkout lacks this exact path. Confirm the build entry point and how the lockfile is generated.",
    "different-spelling": "Compare spelling, letter case and Unicode normalization in Git.",
    "staged-only": "The index has this file. A checkout of HEAD does not.",
    "ignored": "Review the matching ignore rule before deciding whether this lock belongs in Git.",
    "untracked": "Review the untracked file before staging it.",
    "staged-deletion": "This path would disappear in a commit of the current index.",
    "index-conflict": "Resolve the index conflict first.",
    "local-missing": "The index contains a lockfile absent from this working tree.",
}


def quote(value):
    return json.dumps(value, ensure_ascii=True)


def display(report):
    print("HEAD", report["head"][:12])
    for row in report["checks"]:
        print(("\nFAIL  " if row["findings"] else "\nPASS  ") + quote(row["path"]))
        for key in ("head", "index", "local"):
            if key in row:
                info = row[key]
                label = (
                    f"v{info['schema']} / {info['pins']} pins"
                    if info["status"] == "ok"
                    else info["status"]
                )
                print(f"  {key:7} {label}")
        for problem in row["findings"]:
            print(f"  {problem}  {HINTS.get(problem, '')}".rstrip())
        if "ignored_by" in row:
            rule = row["ignored_by"]
            print(f"  rule at {quote(rule['file'])} line {rule['line']}")
        for label in ("staged", "unstaged"):
            if label in row:
                print("  " + label, json.dumps(row[label], sort_keys=True))
    if report.get("other_committed_paths"):
        print("\nElsewhere in HEAD (these do not fill a missing path):")
        for path in report["other_committed_paths"]:
            print("  " + quote(path))
    if "alignment" in report:
        check = report["alignment"]
        print(
            f"\nHEAD alignment: {check['shared']} shared identities, {len(check['differences'])} different"
        )
        for mismatch in check["differences"]:
            print(" ", quote(mismatch["identity"]), " / ".join(mismatch["fields"]))
            for i, paths in enumerate(mismatch["groups"], 1):
                print(f"    variant {i}  " + ", ".join(map(quote, paths)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="Git work-tree root (default: current directory)")
    for name, example in (
        ("workspace", "App.xcworkspace"),
        ("project", "App.xcodeproj"),
        ("package", "."),
        ("file", "Custom/Package.resolved"),
    ):
        parser.add_argument(
            "--" + name,
            action="append",
            default=[],
            metavar=example,
            help="repo-relative path, repeatable",
        )
    parser.add_argument(
        "--align", action="store_true", help="compare pins shared by the selected HEAD files"
    )
    parser.add_argument("--head-only", action="store_true", help="skip index and disk checks")
    parser.add_argument("--json", action="store_true", help="output structured JSON")
    args = parser.parse_args(argv)
    try:
        paths = [expected(kind, path) for kind in SUFFIX for path in getattr(args, kind)]
        report = audit(args.repo, paths, head_only=args.head_only, align=args.align)
    except Error as exc:
        print(f"swiftpin-ci: {exc}", file=sys.stderr)
        return 2
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError):
        print(
            "swiftpin-ci: cannot inspect this checkout. Check Git and the working directory.",
            file=sys.stderr,
        )
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        display(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
