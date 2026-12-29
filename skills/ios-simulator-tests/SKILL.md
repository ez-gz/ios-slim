---
name: ios-simulator-tests
description: Run iOS tests (XCTest, XCUITest, Swift Testing) or use an iOS simulator on this Mac through ios-slim, a queue shared with other agents. Use instead of `xcodebuild test`, `simctl boot` or opening a simulator, also for Maestro, Flutter, screenshots and large Xcode builds, and when a UI test is slow, flaky or stalled.
---

# iOS tests and simulators: ios-slim

Others use this Mac's simulators too. ios-slim lends you some, and takes them back when your process ends.

    ios-slim test Target/Class              # build if needed, then run this class
    ios-slim test 'Target/Suite/test()'     # Swift Testing: keep the single quotes
    ios-slim test                           # all tests of the scheme
    ios-slim test --failed                  # only what still fails
    ios-slim run -- sh -c 'CMD "$SIM_UDID"' # one booted simulator for any other tool (keep the single quotes)
    ios-slim turn build -- xcodebuild build # a large build outside ios-slim test
    ios-slim                                # who has which simulator, and who waits

Run it in the folder with `.ios-slim.json` or the Xcode project. `ios-slim test` runs only Xcode's tests: Flutter, Maestro and Detox go
through `ios-slim run`.

`ios-slim --help` ends with the folder of the docs. Read there:

- `setup.md` if the project has never used ios-slim, or a run asks for a setting;
- `fast-tests.md` before you write UI tests or make slow ones faster;
- `troubleshooting.md` for a message or symptom that isn't below.

## Every run

1. Test the classes you changed. Run everything once, at the end.
2. Runs take minutes. Use your shell tool's background mode with `> /tmp/NAME.log 2>&1`, and read that file. Don't pipe into `tail` or
   `grep`: you would lose the exit code.
3. Don't start it again because it seems slow. While waiting for a simulator it speaks once a minute. A new start gains no place in the queue.
4. Run it outside your sandbox: it needs `~/.cache/ios-slim` and Apple's simulator service. Never set `IOS_SLIM_HOME` to get around that.
   A second queue would take simulators that others are using.

## The result

The last line is the verdict:

| Last line | Exit | Means |
|---|---|---|
| `RESULT: passed` | 0 | No test you asked for failed or went missing. The summary counts the skipped ones |
| `RESULT: built (...)` | 0 | Only built, with `--build`. No test ran |
| `RESULT: failed` | 1 | A test, the build or the run failed. `FAILED` and `PROBLEM` lines above say what |
| `RESULT: not run (...)` | 2 | Nothing was tested. The reason is in the brackets or above it, with the fix |
| `RESULT: not finished (...)` | 130, 143 | It was stopped |

`failed: Target/Class/test` appears as soon as it happens: you can start on it while the rest runs. `stalled once and passed the second time`
counts as passed, but mention it in your report. `result.json` in the run's folder has each test's state, errors and evidence.

## A test failed

1. Read the text file after `on the screen then:`. It lists hidden elements too: if it matters what is visible, open the `.png` beside it.
2. Decide whether the app or the test is wrong. Fix that one, then `ios-slim test --failed`.
3. Passes and fails without a change? `ios-slim test Target/Class/test --repeat 20`. Report how many of the 20 failed; one pass proves nothing.
4. Is it ios-slim? `ios-slim test Target/Class/test --without all` leaves out the libraries. If it passes there, the test usually reads `.exists`,
   `.label` or `.count` right after a wait or a tap, which return sooner here. Fix the test: `waitForExistence` for each element it reads. If it
   fails there but passes with `--without all,slim`, it may need an iOS service that is off: see `troubleshooting.md`.
5. Stalled? Look at the picture it names. Usually a permission alert covers the app, an animation never ends, or the main thread is blocked.

## It waits, or was stopped

- `ios-slim` shows your place and why no more simulators open. To wait less, name fewer classes, or do work that needs no simulator.
- `your session has had N% of the simulator time lately`: run only single classes until the other one is through.
- `stopped this run to protect the Mac`: start again only when `ios-slim doctor` exits 0. If it names a frozen process, tell the user to save
  their work and restart the Mac. Don't restart it yourself.

## Never

- `simctl shutdown all`, `erase` or `delete`, or `killall` on simulators or `xcodebuild`: others are using them.
- Boot a simulator yourself, or run `xcodebuild test` on one called `ios-slim N`.
- Change files in `~/.cache/ios-slim` unless the user asks.
- Add a sleep, a retry or a longer timeout to make a test pass without knowing why it failed.
