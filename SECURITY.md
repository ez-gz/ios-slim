# Security

**Report a problem in private:** [open an advisory](https://github.com/ez-gz/ios-slim/security/advisories/new). Only the latest commit on `main` gets fixes.

What to know before you trust it:

- **It runs commands from the project it tests:** `prepare`, `request`, `lane.up` and `lane.down` in `.ios-slim.json`, as you. So does Xcode with a
  project's build scripts. Read both before you test a project that you don't trust.
- **It loads libraries into the app and the test runner,** in simulators only, with `DYLD_INSERT_LIBRARIES`. They are compiled on your Mac from `inject/`, and replace
  private methods of XCTest and UIKit, two functions of the Swift runtime and two of the system's loader.
  An app that you build to ship has nothing of them.
- **It uses no network** apart from what Xcode, the project and its commands do. It sends nothing to anybody.
- **Its own files** are in `~/.cache/ios-slim` and `/tmp/ios-slim-<your user id>`, which only you can read. `.ios-slim/` in a project has logs, pictures of
  the app and what `lane.up` put into the environment. Look through it before you share it.
