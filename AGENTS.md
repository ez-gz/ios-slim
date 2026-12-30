# Working on ios-slim

ios-slim runs iOS tests for many agents on one Mac.

**To use it on somebody's app, stop here and follow [docs/setup.md](docs/setup.md).** This page is for changing ios-slim itself. For that, read
what [docs/how-it-works.md](docs/how-it-works.md) says about the part you change: The queue, The test run, Contracts, or the technique by its
name. Its decisions stand unless the task is to change them. Before you try to make something faster, look in
[docs/lessons.md](docs/lessons.md) whether it was tried.

## Layout

| Path | What |
|---|---|
| `bin/ios-slim` | Starts `ios_slim/cli.py` |
| `ios_slim/core.py` | Who gets which simulator. Pure: no clock, files or processes |
| `ios_slim/queue.py` | State file, lock, waiting |
| `ios_slim/runner.py` | `ios-slim test` options, checkout lock, class order, lane assignments and final line |
| `ios_slim/build.py` | Fingerprints, build turn, project and library builds, speed library check |
| `ios_slim/xctestrun.py` | Reads targets, selects tests and writes each lane's copy of the test plan |
| `ios_slim/backend.py` | The project's own server for each simulator: runs `lane.up`, answers `request`, schedules `lane.down` |
| `ios_slim/lane.py` | Runs and watches one lane's tests, including retries after a stall |
| `ios_slim/xclog.py` | Parses and combines `xcodebuild` logs. Pure |
| `ios_slim/report.py` | Progress, verdict, `result.json`, `junit.xml`, class times and failures for `--failed` |
| `ios_slim/slim.py`, `machine.py` | iOS services; how strained the Mac is |
| `ios_slim/child.py` | Ends a command when its caller goes |
| `ios_slim/config.py` | Every setting, with its default |
| `ios_slim/install.py` | `install` and `uninstall` |
| `inject/` | Libraries loaded into the app (`app/`, `speed/`) and the test runner (`runner/`). [Add a part](inject/README.md) |
| `kit/` | Files that users copy into their project. The demo compiles `SlimReset.swift` too |
| `examples/Demo` | An ordinary app with ordinary UI tests, in SwiftUI and (scheme `DemoUIKit`) in UIKit |
| `examples/Controls` | 63 small screens, one for each common control or gesture, and 71 UI tests that count what happened |
| `bench/` | `plain.sh` makes the numbers of the README's chart; `run.sh` times one part after the other; `agents.sh` times three agents at once; `scale.sh` runs one suite on 1 to 6 simulators; `crashes.sh` crashes the app on another simulator; `bugs.sh` plants bugs and compares what is found; `compare.py`, `where.py` read the logs |
| `tests/` | Of everything in Python, with a stand-in for `xcodebuild`. No simulator |

## Where to start

| To | Look at |
|---|---|
| Add an option to `ios-slim test`, or a line that it prints | `options` in `ios_slim/runner.py`; what is printed at the end is in `Results` (`ios_slim/report.py`). Add a mode to `tests/fake_xcodebuild.py` and check the output in `tests/test_report.py`. `docs/how-it-works.md` can wait |
| Add a setting | Default in `PROJECT` or `MAC`, check in `_check`, all in `ios_slim/config.py`. Test that in `tests/test_config.py`, and what it does in a run with `Command.settings` (`tests/support.py`) and `tests/fake_xcodebuild.py`. If it names tests, treat it like `skip` in `Plan` (`ios_slim/xctestrun.py`). If it changes the build, add it to `current` in `for_testing` (`ios_slim/build.py`). If its option can change which tests pass, add it to `args.trial` (`ios_slim/runner.py`) |
| Add a faster part | Follow [Add a part](inject/README.md#add-a-part). It starts in `Start.swift` of `inject/app/` or `inject/runner/`, `PARTS` in `ios_slim/xctestrun.py` turns it off, and `test_the_parts_that_are_left_out` in `tests/test_xctestrun.py` checks that |
| Time another call to XCTest | Add it to `install` in `inject/runner/Costs.swift`, with its Objective-C types. `--costs` turns it on and `ios_slim/xclog.py` reads any name |
| Lend simulators to another test tool | `ios-slim run -- COMMAND` does that already. Only Xcode's tests go through `runner.py` |
| Read a new kind of log line | Start at `Log.line` in `ios_slim/xclog.py`. Test in `tests/test_xclog.py` |

## Rules

- **No dependencies.** Python's standard library and what Xcode brings. No daemon.
- **Python 3.9**, Xcode's own. No `match`, no `tomllib`, no `X | Y` types.
- **Speed must not hide a failure.** A test that didn't run, or never ended, fails the run. The last line is always the verdict.
- **Every message says what to do next.** Its reader is usually an agent that has not read the docs.
- **Every speed claim needs a measurement in `docs/evidence.md`**: what ran, how many times, on which Mac, what else was running.
  What didn't work goes in `docs/lessons.md`.
- **Check before replacing a method:** it exists and has the expected type (`Shared.method`). If not, leave that part out and say so.
- **`--without all` is a stock run:** no library, and nothing changed in the `.xctestrun` file but what `lane.up` says. Keep it so.
- **A signal needs an audit** that compares it with looking the slow way, as `IOS_SLIM_CHANGES=audit` does.
- **Nothing to change in a project** unless it wants `kit/`. Don't make the tests know about ios-slim.
- **Less is better.** Before you add a setting, an option or a page, try to do without. A fact is explained on one page.
- **Nothing private.** No names of people, companies or other projects, no home paths, bundle ids, simulator ids or session ids.
- **Style:** compact code; a comment says why, briefly. Docs in short, plain sentences, American spelling, no marketing.

## Testing

The Mac you are on may be running others' tests through the installed ios-slim. Keep your copy away from their queue and their simulators:

```sh
export IOS_SLIM_HOME=$(mktemp -d); echo '{"name": "ios-slim-dev"}' > $IOS_SLIM_HOME/config.json
/usr/bin/python3 -m unittest discover -s tests    # no simulator needed, about two minutes
/usr/bin/python3 -m unittest discover -s tests -p test_report.py    # one file
bin/ios-slim test --help                           # safe, as is --help on every command
```

These need a simulator and load the Mac. Ask first if others are working:

```sh
(cd examples/Demo && ../../bin/ios-slim test)                  # defaults, animations on
(cd examples/Demo && ../../bin/ios-slim test --without all)    # no libraries, still a slim simulator
bench/run.sh                                                   # four ways, four times each, in turns: ~7 min a round
```

After a change to `inject/`, or with a new Xcode, also run the tests in `examples/Controls` with `--without all` and with `--animations off`: about 30
minutes, and what fails only in the second is a fault of ios-slim. Then run with `IOS_SLIM_CHANGES=audit`, and `inject/speed/check.sh` if it was in
`speed/`. `IOS_SLIM_MEMORY=12` makes the queue believe that 12% of memory is free. When you are done: `bin/ios-slim uninstall` with the same
`IOS_SLIM_HOME` deletes the simulators you made. Use a separate clone: `uninstall` also removes the command and skill if installed from this one.
