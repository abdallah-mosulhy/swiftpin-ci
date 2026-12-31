"""Create a throwaway checkout with two different Swift build entry points."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

import swiftpin_ci as cli


def command(root, *args):
    # Demo operations are confined to a newly created temporary repository.
    return subprocess.run(
        [
            "git",
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=example@example.invalid",
            "-c",
            "core.autocrlf=false",
            *args,
        ],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout


def fixture(root):
    command(root, "init", "--quiet")
    manifest = {
        "version": 2,
        "pins": [
            {
                "identity": "atlas",
                "kind": "remoteSourceControl",
                "location": "https://example.invalid/atlas.git",
                "state": {"version": "1.0.0", "revision": "a" * 40},
            }
        ],
    }
    root_file = root / cli.LOCK
    root_file.write_text(json.dumps(manifest), encoding="utf8")
    (root / ".gitignore").write_text("*.xcworkspace/\n", encoding="utf8")
    command(root, "add", ".gitignore", cli.LOCK)
    command(root, "commit", "-qm", "Commit only the package lock")
    target = root / cli.expected("workspace", "Notes.xcworkspace")
    target.parent.mkdir(parents=True)
    target.write_bytes(root_file.read_bytes())


def isolated_env():
    return {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }


if __name__ == "__main__":
    environment = isolated_env()
    os.environ.clear()
    os.environ.update(environment)
    with tempfile.TemporaryDirectory() as tmp:
        fixture(Path(tmp))
        print("This synthetic checkout has one committed lockfile and one ignored copy.")
        code = cli.main(["--repo", tmp, "--workspace", "Notes.xcworkspace"])
        if code != 1:
            raise SystemExit("Unexpected demo result")
