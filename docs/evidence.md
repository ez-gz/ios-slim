# Evidence: what was measured, and how far to trust it

For a skeptic, and for whoever adds a measurement. The cleanest result is first, then another Mac, [what is not proven](#what-is-not-proven), and the
details. [How ios-slim works](how-it-works.md#every-technique) says what each part does.

- **Every time on this page is from one Mac:** M1 Max (8 fast and 2 slow cores), 32 GB, Xcode 27.3, iOS 27.2 simulators.
- **One app was timed with this code,** the demo in `examples/Demo`. Times of the *private app* are from the older scripts that ios-slim grew out of,
  mostly one run each way while other work ran on the Mac. Read a few percent there as noise.
- **Test time** is the sum of the tests' own durations. **Wall time** is what passes on a clock.

## The demo app, four ways on the same simulator

13 ordinary UI tests, on one simulator that was slim in all four, with the app built already. `bench/run.sh 4` ran them 16 times on 2026-12-28, four
runs of each kind, in turns, while single tests of another project ran on a second simulator. All 13 passed in every run.

| | Test time, 4 runs | Average | Less than the first | Wall time |
|---|---|---|---|---|
| As Xcode runs them (`--without all`) | 147 to 150 s | 148 s | | 154 s |
| With ios-slim, nothing changed in the project (`--without session`) | 103 to 107 s | 105 s | 29% | 111 s |
| … and animations off (`--animations off`) | 88 to 94 s | 90 s | 39% | 96 s |
| … and the app starts over (`kit/SlimReset.swift`) | 24 to 25 s | 24 s | 84% | 30 s |

The fastest run of each kind was slower than the slowest of the next. By test, from the 2 or 3 logs of each kind that were kept: ios-slim made all 13
faster, by 1.3 to 8.6 s. Animations off saved up to 5.2 s in 11 and nothing in 2. Starting over saved 5.2 to 5.5 s in 12; the first test still
launches the app.

This leaves out what several simulators, slimming and skipped builds gain. Tests that wait little gain less.

## Another Mac: it works there, no times yet

GitHub's `macos-26` runner has 3 cores, Xcode 26.6 and iOS 26.5. On 2026-12-29 these passed there, with the first published version, commit `3755947`
([the log](https://github.com/ez-gz/ios-slim/actions/runs/52466034746/job/162313331154)):

- all unit tests of ios-slim;
- the check of the speed library against the Swift runtime: 0 wrong in 2,387,387 random pairs and 56,489 conformances;
- the demo's unit test and 4 of its 13 UI tests.

One part was left out, [a search](how-it-works.md#a-cheap-search-of-libraries) that iOS 26.5 doesn't have. The same steps passed on GitHub's
`xcode-27` runner with Xcode 27.3 and iOS 27.2, commit `5a4591e` ([the
log](https://github.com/ez-gz/ios-slim/actions/runs/52468313714/job/162313611728)). Neither says anything about speed.

## What is not proven

- **That it is faster on any other Mac, Xcode or iOS,** or, with this code, in any app but the demo.
- **What it gains in a large suite.** The private app's numbers are from the older scripts, not from this code.
- **How it compares with Xcode's own parallel testing.** Not measured.
- **What each part gains alone** over plain XCTest. `--without` makes it easy to measure; nobody has.
- **That tests are less flaky, or more.** Nobody counted before and after.
- **What slimming saves in memory** on a macOS without the memory bug. Only the slim side was measured here.
- **UIKit, React Native and Flutter apps.** The fast answers about conformance help SwiftUI most.
- Smaller gaps: three simulators against four, the compile cache in a second project, screen recording off by itself, and the speed library without
  the `URLCache` change that its first measurement had.

## Against plain `xcodebuild test`

This is what somebody who installs ios-slim sees, from command to verdict: `xcodebuild test` on a new simulator as Xcode makes it, against
`ios-slim test --animations off` with the app starting over. The app was built already. One simulator at a time, three runs each in turns on
2026-12-28, after one warm-up each. All 13 UI tests and the unit test passed every time.

| | Wall time | Average | Time in the UI tests |
|---|---|---|---|
| `xcodebuild test` | 287, 219, 292 s | 266 s | 246, 206, 280 s |
| `ios-slim test`, everything on | 38, 39, 34 s | 37 s | 25, 24, 23 s |

**The Mac was very busy with other projects** (load average 250 to 380), which hurts the slower side more. On the calmer Mac of the first table the
tests as Xcode runs them took 148 s. The first table is the better guide. Afterwards 165 processes ran in the stock simulator and 126 in the slim one.
`bench/plain.sh` does this comparison.

## Measure it on your own project

```
PROJECT=/path/to/app bench/run.sh 4 MyAppUITests
```

It runs those tests the four ways of the first table, in turns, on one slim simulator, and compares them. On the demo a round takes ~7 minutes. Keep
other heavy work off the Mac. The logs stay in `bench/results/<date>`.

- **`bench/compare.py BEFORE... -- AFTER...`** says whether a change is bigger than the noise (an exact Mann-Whitney test). It takes run folders or
  saved `xcodebuild` logs. Give it at least four runs a side, taken in turns. Its wall time is `seconds` in `result.json`, which begins when the run
  gets its first simulator: the build and the wait before that are not in it. The times that `bench/run.sh` prints have both.
- **`bench/where.py .ios-slim/runs/<run>`** divides a run's time into launching, waiting, looks, taps, typing and swipes.

## Gain by part

"Suite" is a full run of the private app's tests. "One run" means one run each way.

| Part | Before | After | How measured |
|---|---|---|---|
| **The simulator** | | | |
| Services off | 208 processes, 9.0 GB | 113 processes, 3.8 GB | Once, with 68 services off, on a macOS with a memory bug |
| Services off, macOS without the bug | not measured | 482 MB at boot, 850 MB after 3 min | Once |
| Log service off | 2.2 of 10.9 s of service CPU a minute | 0 | Once |
| Five services that restart | ~25 starts a minute, 0.15 core | 0 | Once, one simulator |
| Stopping what comes back | ~30 s for a restart | not timed | Seen in every run before |
| **The run** | | | |
| Four simulators, not two | 638, 694 s | 386 to 527 s; 386 to 436 s without the first try | Suite, 2 runs and 6 runs |
| One list of classes | Lanes end up to 60 s apart | 11 s | Suite, one run |
| `--share tests` | Two classes 114 s; demo 35, 35, 37 s | 81 s on 3 simulators; demo 31, 32, 32 s | One run; demo 3 each |
| No log stream | 155 s | 135 s | Same tests, one run |
| Starting and ending at once | ~15 s at the start, 15 to 30 s at the end | 0 | Read from one run |
| Watching without small programs | ~160 process starts a second | 0 | Counted |
| **The test process** | | | |
| Fast waits | 187 s, looking every 0.1 s | 177 s | 15 tests, one run |
| `exists` stops at the first match | 44 ms | 14 ms | Averages; 89 answers compared, all equal |
| Stillness, and taps that end early | Suite 12:01; pauses 221 s | 10:32; pauses 94 s | Same 206 tests, one run |
| Runner without accessibility | 5.5, 4.7, 5.0, 5.0, 5.0, 5.1 s to the first test; run 17.7 s | 2.7, 2.5, 2.5, 2.5, 2.5, 2.6 s; run 15.0 s | Demo, one class of 4 tests, 6 runs each in turns, busy Mac |
| **The app process** | | | |
| Swiped lists | Suite 9:45 (585 s) | 8:52 (532 s); the next three 541 to 555 s | Same 214 tests, one run. 30 to 44 s is the fairer figure |
| Speed library | 187 s, 143 s of CPU | 165 s, 126 s of CPU | 15 tests, one run |
| Speed library and fast waits | 187 s, 143 s of CPU, 490 looks | 154 s, 117 s of CPU, 409 looks | 15 tests, one run |
| Conformance: a table, not a filter | 238 s of app CPU | 201 s | 19 tests, two runs each |
| Cheaper looks | 35 ms | 24.5 ms | Once |
| Cheap search of libraries | 0.76 ms | 0.002 ms | Once, a repeated search |
| **The build** | | | |
| No build when nothing changed | `xcodebuild` plans, then loads the project | ~14 s and ~5 s less | Once each |
| Compile cache | First build of a checkout 124 s | 58 s, a third of the CPU | Once |
| **The project's side** | | | |
| Starting over | Demo 90 s; private app ~6 s a test | Demo 24 s; ~1 s, later 0.44 s | Demo 4 runs each |
| Animations off | Demo 105 s | 90 s | 4 runs each, in turns |
| Animations off, app starts over | Demo 42, 42 s (wall 50, 52 s; idle 17.2 to 17.7 s) | 26, 25 s (wall 34, 34 s; idle 1.4 to 1.5 s) | 2 runs each in turns, busy Mac |
| `"request"` | ~20 s a class | ~0.3 s | One look each |
| A backend kept warm | 33 to 40 s a run | 6 s | Private app's own script |
| One snapshot, not a read per row | One class 103 s | 65 s | With fast waits and the speed library |
| `VACUUM (ANALYZE)` after a restore | A search 220 to 310 ms | 10 to 30 ms | Same queries |

**The 15 tests of the speed library:** the slower side already looked every 0.1 s, ended taps early and kept the app running, so the gain over
XCTest's own waits isn't in there. The library also kept `URLCache` off the disk then, which ios-slim doesn't do now.

**It does little for a small app.** The demo, with animations off and starting over, took 23.2, 23.5, 23.5, 23.1 s of tests with the speed library and
23.8, 24.1, 31.5, 23.7 s without (4 runs each in turns, a busy Mac). Something else disturbed the 31.5; without that run it is about 2%. This was
before the runner's faster start, which is part of `speed` too.

**Where the private app's CPU went before the speed library** (samples): XCTest reading the screen 25%, conformance 11 to 16%, typing statistics 7.5
to 9.9%, `URLCache` on disk 5.6%, the app's own code 4.7%. A query took ~33 ms and a snapshot ~48 ms; 999 looks in 23 tests were 44 of 153 s.

**Slimming on a macOS without the memory bug:** simslim [measured](https://github.com/MobAI-App/simslim) 2,646 MB against 688 MB after a boot, on iOS
27.3 with its own list.

## Four, five or six simulators

One run each, 300 tests of the private app, the Mac free:

| Simulators | Wall time | Test time | Failed |
|---|---|---|---|
| 4 | 387 s | 1,412 s | 0 |
| 5 | 365 s | 1,550 s | 2 |
| 6 | 361 s | 1,722 s | 3 |

From four to six the run got 7% shorter, each test 22% longer, and tests began to fail. A later pair, with a faster speed library and a quiet Mac: 5
took 399 s and 4 took 472 s (353 tests, one run each, 0 failed, nothing swapped, CPU 93% and 84% busy). So on 8 fast cores four is the safe default,
and `{"lanes": 5}` in `~/.cache/ios-slim/config.json` is worth a try if nobody works on the Mac meanwhile. On four simulators a test took ~1.2 times
as long as on two.

## Checks that count

These are counts, so a busy Mac doesn't change them.

- **Changes of the screen:** the audit saw 270 and missed 2, both system pop-ups, which the look every 0.3 s found. In the demo 12 seen, 0 missed.
- **Conformance:** the table has 131,163 entries. 0 wrong answers in 96,534 known conformances, 5,278,271 random pairs, and 34,333 refusals about
  classes, tuples and functions. A "no" took 0.45 µs, against 390 µs.
- **Lost taps:** 30 of 30 repaired, 0 false alarms in 1,260 good taps.
- **Waiting for idle:** the slowest of 2,489 healthy waits took 1.8 s. ios-slim calls it a stall at 20 s.
- **New simulators** (a demo test, plain `xcodebuild` but for one simulator): never slimmed, ready in 28 s and 3 of 4 launches hung for over 15 s.
  Slim from the first boot, ready in 59 to 62 s and 7 of 15 hung. A full first boot and then slim, as ios-slim does it, ready in 49 to 52 s and 0 of
  20 hung.
- **What ios-slim itself costs:** a waiting job 0.8 to 1.0 ms of CPU a second (12 MB) when it looked once a second; now it looks three times. The
  guard 2.8 ms a second (26 MB). `ios-slim` alone 50 ms, once. Afterwards only a `sleep`, for the half-hour timer.

## History of the private app

A SwiftUI app with a real backend for each simulator, always with animations off, measured with the older scripts. One full run per line, on a shared
Mac. In italics: the suite or the app grew.

| Wall | Simulators | Passed | What changed | What else changed |
|---|---|---|---|---|
| 25:33 | 1 | – | Baseline | |
| 12:40 | 2 | – | Second simulator | |
| 11:09 | 2 | 184 | Slimmer simulators | 6 duplicate tests folded, app log off, fewer launches |
| *12:01* | 2 | 206 | *22 more tests* | |
| 10:32 | 2 | 206 | Stillness, and taps that end early | Nothing: same tests, same app |
| 10:05 | 2 | 211 | `exists` stops at the first match | A double reset fixed; 5 more tests |
| *10:35* | 2 | – | *More app code* | From a note; the nearest logged run is 638 s, beside a compile |
| 9:45 | 2 | 214 | Early absence checks, one list of classes | Second database kept warm; no alert check per touch |
| 8:52 | 2 | 214 | Swiped lists go to their end | Nothing: same tests |
| *10:38* | 2 | 254 | *40 more tests* | macOS 27.3 without the memory bug, new container runtime |
| 6:38 | 4 | 254 | Four simulators | 3 savings of app CPU, steadier taps |
| 6:31 | 4 | 266 | 12 more tests, 190 of all are UI tests | Mac to itself |

Only two steps were clean, 12:01 to 10:32 and 9:45 to 8:52, and each is still one run a side. 8:52 was a lucky run: the next three took 555, 546 and
541 s. In tests a minute, 6:31 did 71% more than 10:38 (266 in 391 s, 254 in 638 s).
