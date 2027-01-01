# SwiftPin CI · Xcode Cloud Package.resolved checks

**Will a fresh checkout contain the `Package.resolved` your build expects?**

[**Try the browser example ↗**](https://abdallah-mosulhy.github.io/kitfold-html/examples.html#swiftpin-ci) · [Downloads](https://github.com/abdallah-mosulhy/swiftpin-ci/releases/latest) · No sign-in

[![Notes.xcworkspace → Check tracked files → Locate missing pin](walkthrough.gif)](https://abdallah-mosulhy.github.io/kitfold-html/examples.html#swiftpin-ci)

You committed a lockfile. Xcode Cloud still says *a resolved file is required*. A Swift package at the repo root and an Xcode workspace can use different paths. Check the one in the error before changing how your build resolves dependencies.

[Download v1.0.0](https://github.com/abdallah-mosulhy/swiftpin-ci/releases/tag/v1.0.0) · [Arabic guide](README.ar.md) · MIT · Python 3.10+ and Git

```console
$ python3 swiftpin_ci.py --workspace Notes.xcworkspace
HEAD 609a37c78e87

FAIL  "Notes.xcworkspace/xcshareddata/swiftpm/Package.resolved"
  head    missing
  index   missing
  local   v2 / 1 pins
  head-missing  A checkout lacks this exact path. Confirm the build entry point and how the lockfile is generated.
  ignored  Review the matching ignore rule before deciding whether this lock belongs in Git.
  rule at ".gitignore" line 1

Elsewhere in HEAD (these do not fill a missing path):
  "Package.resolved"
```

**Try the example** with a temporary Git repository. It needs no Swift toolchain, accounts or network after cloning.

```sh
git clone https://github.com/abdallah-mosulhy/swiftpin-ci.git
cd swiftpin-ci
python3 demo.py
```

The example intentionally triggers a failure and cleans up its own fixture. The checker itself only reads your checkout.

## Run it on your project

Use the [single Python file](https://github.com/abdallah-mosulhy/swiftpin-ci/releases/download/v1.0.0/swiftpin_ci.py) directly or install the release wheel into a virtual environment with `python3 -m pip install ./swiftpin_ci-1.0.0-py3-none-any.whl`. The installed command is `swiftpin-ci`.

Pass paths relative to the Git root. Use the same entry point as your build. Add `--repo /path/to/checkout` when running from elsewhere.

| Build | Option | Exact file checked |
| --- | --- | --- |
| xcodebuild -workspace | `--workspace App.xcworkspace` | `App.xcworkspace/xcshareddata/swiftpm/Package.resolved` |
| xcodebuild -project | `--project App.xcodeproj` | `App.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved` |
| swift build | `--package Packages/Foo` | `Packages/Foo/Package.resolved` |
| Custom location | `--file Path/Package.resolved` | The path you provide |

If the build log names a specific file, strip the checkout prefix and use `--file`. Pick only the paths your workflow requires. Some projects intentionally generate lockfiles during CI or have no external dependencies.

### Check the commit that CI will build

```sh
# After checkout, before invoking Xcode
python3 tools/swiftpin_ci.py --head-only --project iOS/Notes.xcodeproj --json
```

This assumes you saved the script under `tools/`. It reads the current HEAD commit, including a detached HEAD. A file in the wrong location, a case-only mismatch and a malformed lockfile can all look like “it works here” locally. Other tracked lockfiles are listed when a requested path is missing. They are clues, never automatic substitutes.

### Spot changes before pushing

```sh
swiftpin-ci --repo ~/Projects/Notes --workspace Notes.xcworkspace
```

By default you see three snapshots. **HEAD** is in the current commit, **index** is staged for the next commit, and **local** is present on disk. An ignored file can show its rule location and line number. Check whether the path is supposed to be generated or versioned. For a checked-in lockfile, resolve through the intended workspace and review the diff before committing. Avoid copying a different target's lockfile blindly.

- `staged-only` means a new file is staged. The current commit still lacks it.
- `unstaged-change` means the disk and index disagree. The report counts pins added, removed and changed. It also flags schema and origin hash changes.
- `index-conflict`, missing files, unsupported links and unrecognized formats fail the check. Formatting and pin order alone do not.

### Require shared pins to match across related builds

```sh
swiftpin-ci --head-only --package . --project Notes.xcodeproj --align
```

By default each lockfile stands on its own. With `--align`, the tool compares **only identities present in at least two selected, readable HEAD files**. It groups paths with identical pins, then labels differences in source, version, branch or revision. A package used by only one target does not count as drift. Zero shared identities is reported explicitly.

```text
HEAD alignment: 12 shared identities, 1 different
  "atlas" revision
    variant 1  "Notes.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved"
    variant 2  "Package.resolved"
```

Different versions can be intentional. Enable this policy only for builds meant to agree. Source comparisons use literal kind, location and original location, so SSH and HTTPS URLs may differ even for the same library.

## CI contract and limits

- Exit **0** means the selected checks passed, **1** means a finding, **2** means usage or inspection failed. With `--json`, 0 and 1 produce a report on stdout. Look for `ok`, `checks[].findings` and optional `alignment.differences`.
- Reports include the commit, paths, counts, and shared package identities for alignment findings. No raw package URLs, ignore patterns, revision strings or lockfile bodies are copied into reports. Review private path and identity names before sharing.
- Checks the shape and selected fields of UTF-8 v1, v2 and v3 lockfiles up to 4 MiB each, with up to 64 selected paths. V1 identity is approximated from the last repository URL component. Mirror configuration, Swift version constraints, validity of a manifest and semantic version syntax are outside scope. The stored origin hash is compared as data and never recomputed.
- Uses local Git metadata and blobs. Run on a trusted, complete work tree with a commit and a recent Git version. No Swift command, Xcode invocation, dependency installation, checkout, index update or file repair. Avoid sparse or partial clones and concurrent edits. For submodules, point `--repo` at their own root. A pass does not guarantee resolution or a successful build.

## Development

Run `python3 -m unittest -v` in this repository. Tests build disposable checkouts for ignored workspaces, case changes, staged deletions, merge conflicts and other states. No third-party Python dependencies are needed to run the tests.

[Apple's CI guidance](https://developer.apple.com/documentation/xcode/making-dependencies-available-to-xcode-cloud) · [SwiftPM lockfile implementation](https://github.com/swiftlang/swift-package-manager/blob/main/Sources/PackageGraph/ResolvedPackagesStore.swift) · [Example of a missing workspace lockfile](https://github.com/wei18/Sudoku/issues/96)

## Related tools

- [Case Origin](https://github.com/abdallah-mosulhy/case-origin) — Trace a case-sensitive filename conflict back to a Git commit.
- [Pathsolo](https://github.com/abdallah-mosulhy/pathsolo) — Find files that would stop triggering CI on their own.
