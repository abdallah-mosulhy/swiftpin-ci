import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import demo
import swiftpin_ci as cli

W = "Notes.xcworkspace"
WORK = "Notes.xcworkspace/xcshareddata/swiftpm/Package.resolved"
ROOT = "Package.resolved"
PROJECT = "Notes.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved"


def lock(version=2, *, name="atlas", rev="a", source="https://example.invalid/atlas.git"):
    state = {"version": "1.0.0", "revision": rev * 40}
    if version == 1:
        return {
            "version": 1,
            "object": {"pins": [{"package": "DisplayName", "repositoryURL": source, "state": state}]},
        }
    return {
        "version": version,
        "pins": [{"kind": "remoteSourceControl", "identity": name, "location": source, "state": state}],
    }


def read(doc):
    return cli.read(json.dumps(doc).encode())


class Parser(unittest.TestCase):
    def test_paths(self):
        self.assertEqual(cli.expected("project", "Notes.xcodeproj"), PROJECT)
        self.assertEqual(cli.expected("workspace", "./" + W + "/"), WORK)
        self.assertEqual(cli.expected("package", "."), ROOT)
        self.assertEqual(cli.expected("package", "My Lib/😀"), "My Lib/😀/" + ROOT)

    def test_rejected_paths(self):
        for value in ("/etc", "../foo", "C:/outside", "x/.git/y", "bad\npath", "x/../b", ""):
            with self.subTest(value=value), self.assertRaises(cli.Error):
                cli.expected("package", value)
        for opt, value in (
            ("workspace", "Foo.xcodeproj"),
            ("project", W),
            ("file", "NotPackage.resolved"),
        ):
            with self.assertRaises(cli.Error):
                cli.expected(opt, value)

    def test_v1_display_name_is_not_identity(self):
        self.assertEqual(read(lock(1)).pins, read(lock(2)).pins)

    def test_registry_pin(self):
        doc = lock(3)
        doc["pins"][0].update(
            kind="registry", identity="scope.pkg", location="", state={"version": "1.0.0"}
        )
        self.assertEqual(read(doc).status, "ok")

    def test_branch_and_revision_pins(self):
        doc = lock(2)
        for state in ({"branch": "main", "revision": "a" * 40}, {"revision": "f" * 40}):
            doc["pins"][0]["state"] = state
            self.assertEqual(read(doc).status, "ok")

    def test_bad_shapes(self):
        doc = lock()
        doc["pins"][0]["state"] = {"branch": "main"}
        for broken in [
            True,
            {},
            doc,
            {"version": 4, "pins": []},
            {"version": True, "pins": []},
            {"version": 2, "pins": {}},
            {"version": 3, "pins": [{}]},
            {"version": 3, "pins": [None]},
        ]:
            self.assertEqual(read(broken).status, "unreadable-format")

    def test_duplicates(self):
        doc = lock()
        doc["pins"].append(lock(name="ATLAS")["pins"][0])
        self.assertEqual(read(doc).status, "unreadable-format")
        self.assertEqual(cli.read(b'{"version":2,"pins":[],"pins":[]}').status, "unreadable-format")

    def test_limit(self):
        self.assertEqual(cli.read(b" " * (cli.MAX_BYTES + 1)).status, "too-large")

    def test_shared_only(self):
        result = cli.alignment({"root": read(lock()), "app": read(lock(name="separate"))})
        self.assertEqual(result, {"differences": [], "shared": 0})

    def test_source_and_revision(self):
        report = cli.alignment(
            {
                "a": read(lock()),
                "b": read(lock(3)),
                "c": read(lock(2, rev="b", source="https://unpublished.example/mirror")),
            }
        )
        self.assertEqual(
            report["differences"],
            [{"identity": "atlas", "groups": [["a", "b"], ["c"]], "fields": ["source", "revision"]}],
        )

    def test_unknown_data_not_echoed(self):
        redacted = cli.alignment(
            {"a": read(lock(name="secret@test")), "b": read(lock(name="secret@test", rev="b"))}
        )
        self.assertNotIn("secret", json.dumps(redacted))
        self.assertEqual(cli.read(b"\x80").status, "unreadable-format")


class GitCheckout(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, demo.isolated_env(), clear=True)
        env.start()
        self.addCleanup(env.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        demo.fixture(self.root)

    def git(self, *args):
        return demo.command(self.root, *args)

    def write(self, path, data):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def check(self, path=ROOT):
        return cli.audit(self.root, [path])["checks"][0]

    def run_cli(self, *args):
        output, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(err):
            code = cli.main(["--repo", str(self.root), *args])
        return code, output.getvalue(), err.getvalue()

    def test_workspace_ignored_root_committed(self):
        code, out, err = self.run_cli("--workspace", W, "--json")
        self.assertEqual((code, err), (1, ""))
        report = json.loads(out)
        self.assertEqual(report["checks"][0]["ignored_by"], {"file": ".gitignore", "line": 1})
        self.assertEqual(report["other_committed_paths"], [ROOT])
        self.assertEqual(report["checks"][0]["findings"], ["head-missing", "ignored"])

    def test_project_fully_missing(self):
        row = self.check(PROJECT)
        self.assertEqual(row["findings"], ["head-missing"])
        self.assertEqual(row["local"]["status"], "missing")

    def test_untouched_index_and_files(self):
        index = self.root / ".git/index"
        before = (index.stat().st_mtime_ns, index.read_bytes(), (self.root / ROOT).read_bytes())
        self.assertEqual(self.run_cli("--package", ".")[0], 0)
        self.assertEqual(
            before, (index.stat().st_mtime_ns, index.read_bytes(), (self.root / ROOT).read_bytes())
        )

    def test_untracked_negation(self):
        (self.root / ".gitignore").write_text("*.resolved\n!Package.resolved\n", encoding="utf8")
        self.assertIn("untracked", self.check(WORK)["findings"])

    def test_index_only(self):
        self.git("add", "-f", WORK)
        self.assertEqual(self.check(WORK)["findings"], ["head-missing", "staged-only"])

    def test_staged_deletion(self):
        self.git("rm", "--cached", ROOT)
        self.assertEqual(self.check()["findings"], ["staged-deletion", "untracked"])

    def test_missing_on_disk(self):
        (self.root / ROOT).unlink()
        self.assertEqual(self.check()["findings"], ["local-missing"])

    def test_independent_deltas(self):
        self.write(ROOT, lock(rev="c"))
        self.git("add", ROOT)
        self.write(ROOT, lock(3, name="other"))
        row = self.check()
        self.assertEqual(row["findings"], ["staged-change", "unstaged-change"])
        self.assertEqual(row["staged"]["changed"], 1)
        self.assertEqual(row["unstaged"]["removed"], 1)
        self.assertEqual(row["unstaged"]["added"], 1)
        self.assertTrue(row["unstaged"]["schema_changed"])

    def test_origin_hash_matters(self):
        self.write(ROOT, lock(3))
        self.git("add", ROOT)
        self.write(ROOT, dict(lock(3), originHash="x"))
        self.assertTrue(self.check()["unstaged"]["origin_changed"])

    def test_json_formatting_ignored(self):
        self.write(ROOT, lock())
        self.assertEqual(self.check()["findings"], [])

    def test_head_only(self):
        (self.root / ROOT).write_text("corrupt private data", encoding="utf-8")
        code, out, err = self.run_cli("--package", ".", "--head-only")
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("local", out)
        self.assertEqual(self.check()["findings"], ["local-unreadable-format"])

    def test_exact_spelling(self):
        self.git("mv", ROOT, "intermediate")
        self.git("mv", "intermediate", "package.resolved")
        self.git("commit", "-qm", "Lowercase name")
        row = cli.audit(self.root, [ROOT], head_only=True)["checks"][0]
        self.assertEqual(row["spelling_candidates"], ["package.resolved"])
        self.assertIn("different-spelling", row["findings"])

    def test_no_raw_urls_or_versions(self):
        self.write(WORK, lock(3, source="https://user:secret@example.invalid/mirror"))
        self.git("add", "-f", WORK)
        self.git("commit", "-qm", "Separate context")
        self.assertEqual(self.run_cli("--package", ".", "--workspace", W)[0], 0)
        for extra in ([], ["--json"]):
            code, out, err = self.run_cli("--package", ".", "--workspace", W, "--align", *extra)
            self.assertEqual(code, 1)
            self.assertIn("source", out)
            for marker in ("secret", "example.invalid", "1.0.0"):
                self.assertNotIn(marker, out + err)

    def test_filename_with_spaces_and_unicode(self):
        path = "App عربي/" + ROOT
        self.write(path, lock())
        self.git("add", path)
        self.git("commit", "-qm", "Package")
        self.assertEqual(self.run_cli("--package", "App عربي")[0], 0)

    def test_bad_arguments(self):
        for args in [
            (),
            ("--package", ".", "--align"),
            ("--file", "../Package.resolved"),
            ("--package", ".", "--package", ".", "--align"),
        ]:
            self.assertEqual(self.run_cli(*args)[0], 2)

    def test_non_root(self):
        with self.assertRaises(cli.Error):
            cli.audit(self.root / W, [ROOT])

    def test_git_symlink(self):
        oid = self.git("rev-parse", "HEAD:" + ROOT).strip().decode()
        self.git("update-index", "--add", "--cacheinfo", "120000," + oid + "," + WORK)
        self.assertIn("index-link", self.check(WORK)["findings"])

    def test_unmerged_index(self):
        oid = self.git("rev-parse", "HEAD:" + ROOT).strip().decode()
        self.git("update-index", "--force-remove", ROOT)
        subprocess.run(
            ["git", "update-index", "--index-info"],
            cwd=self.root,
            check=True,
            input=f"100644 {oid} 2\t{ROOT}\n100644 {oid} 3\t{ROOT}\n".encode(),
        )
        self.assertIn("index-conflict", self.check()["findings"])


if __name__ == "__main__":
    unittest.main()
