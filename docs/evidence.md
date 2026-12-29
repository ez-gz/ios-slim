# Evidence

What was measured, on what, and how far to trust it.

- **One Mac:** M1 Max (8 fast and 2 slow cores), 32 GB, Xcode 27.3, iOS 27.2 simulators. Every number here is from this Mac.
- **One app timed with this code:** `examples/Demo`. All private-app numbers below come from the older scripts ios-slim was extracted from, mostly one run per side while other work ran on the Mac. Read a few percent as noise.
- **Definitions:** "Test time" is the sum of reported test durations (longer than wall time across multiple simulators). "Wall" is start to report, including a build if needed.

## The demo app

`examples/Demo`: 13 ordinary XCUITests on one already-slim simulator. `bench/run.sh 4` ran them 16 times on 2026-12-28 (four runs of each kind, in turns) while single tests of another project ran on a second simulator. All 13 passed in every run.

| Mode | Test time (4 runs) | Average | vs stock | Wall avg |
|---|---|---|---|---|
| As Xcode runs them (`--without all`) | 147 to 150 s | 148 s | | 154 s |
| `ios-slim test`, project unchanged (`--without session`) | 103 to 107 s | 105 s | 29% less | 111 s |
| … and animations off (`--animations off`) | 88 to 94 s | 90 s | 39% less | 96 s |
| … and app starting over (`kit/SlimReset.swift`) | 24 to 25 s | 24 s | 84% less | 30 s |

The fastest run of each mode was slower than the slowest of the next. Per test (from 2–3 kept logs per mode): ios-slim cut all 13 by 1.3 to 8.6 s; animations off cut up to 5.2 s from 11 and 0 from 2; starting over cut 5.2 to 5.5 s from 12 (the first test still launches). Excluded: multiple simulators, slimming (stock used the same slim simulator), and build time. Suites with few waits gain less.

A separate animations check with starting over on (two runs each, in turns, busy Mac; all 13 passed): `on` took 42 s, 42 s (wall 50 s, 52 s; waiting for idle 17.2 to 17.7 s) vs `off` 26 s, 25 s (wall 34 s, 34 s; idle 1.4 to 1.5 s) — 39% less test time.

### Against plain `xcodebuild test`

The table above compares tests on the same slim simulator. This is what someone who installs ios-slim sees: `xcodebuild test` on a new
simulator as Xcode makes it, against `ios-slim test --animations off` with the kit, from command to verdict. The app was built already, one
simulator at a time, three runs each in turns on 2026-12-28, after one warm-up run each. All 13 UI tests and the unit test passed every time.

| | Wall | Average | Time in the UI tests |
|---|---|---|---|
| `xcodebuild test` | 287, 219, 292 s | 266 s | 246, 206, 280 s |
| `ios-slim test`, everything on | 38, 39, 34 s | 37 s | 25, 24, 23 s |

The Mac was very busy with other projects (load average 250 to 380), which hurts the slower side more: on the calmer Mac of the first table
the tests as Xcode runs them took 148 s. Afterwards 165 processes ran in the stock simulator and 126 in the slim one. Xcode's own parallel
testing was not measured.

## Measure it on your own project

`bench/run.sh [ROUNDS] [TEST...]` runs all four modes above in turns (`stock`, `unchanged`, `still`, `kit`) on one already-slim simulator, four rounds by default (~7 min a round on the demo), then runs `bench/compare.py`:

```
PROJECT=/path/to/app bench/run.sh 4 MyAppUITests
```

Keep other heavy work off the Mac while it runs. Raw logs stay in `bench/results/<date>`.

- **`bench/compare.py BEFORE... -- AFTER...`** runs an exact Mann-Whitney test on ios-slim run folders or saved `xcodebuild` logs and reports whether the change beats run-to-run noise (use at least four runs per side, taken in turns).
- **`bench/where.py .ios-slim/runs/<run>`** breaks a run down by XCTest step (launching, waiting, looks, taps, typing, swipes).

## Gain by part

All private-app numbers are from older scripts, one run per side unless noted.

| Part | Before | After | How measured |
|---|---|---|---|
| Starting over (`session`) | ~6 s/test (Demo: 90 s) | ~1 s, later 0.44 s (Demo: 24 s) | Private suite; Demo 4 runs each |
| Animations off | Demo: 105 s (with reset: 42 s) | 90 s (with reset: 26 s) | Demo, 4 and 2 runs each, in turns |
| Multiple simulators | 638 s, 694 s on 2 | 386 to 527 s on 4 (386 to 436 s after first try) | 6 unshared runs on 4 vs 2 on 2 |
| Waits (`waits`) | 187 s vs 0.1 s poll; `exists` 44 ms | 177 s; `exists` 14 ms | 15 tests A/B (1 run); 89 checks |
| Taps (`taps`) | Pause before taps 221 s; suite 12:01 | 94 s; suite 10:32 | Full run (same tests, 1 run each) |
| Scroll (`scroll`) | Suite 9:45 (585 s) | 8:52 (532 s; next 3 took 541–555 s) | Fairer reading: 30 to 44 s saved |
| Speed library (`speed`) | 187 s (143 s CPU); looks 35 ms | 165 s (126 s CPU); looks 24.5 ms | 15 tests A/B (1 run; see below) |
| Test runner without accessibility (`speed`) | 5.5, 4.7, 5.0, 5.0, 5.0, 5.1 s to the first test; run 17.7 s | 2.7, 2.5, 2.5, 2.5, 2.5, 2.6 s; run 15.0 s | Demo, one class of 4 tests, 6 runs each, in turns, busy Mac |
| Waits + Speed together | 187 s, 143 s CPU, 490 looks | 154 s, 117 s CPU, 409 looks | 18% less time and CPU (15 tests) |
| Slim simulator (`slim`) | 208 procs, 9.0 GB | 113 procs, 3.8 GB (fixed macOS: 482 MB boot, 850 MB at 3 min) | 1 run, 68 services off, old macOS |
| Log service (`diagnosticd`) | 2.2 of 10.9 s service CPU/min | off | 1 measurement |
| Five restarting services | ~25 starts/min, 0.15 core | off | 1 measurement per simulator |
| App log stream off | 155 s | 135 s | Same tests, 1 run each |
| Sharing tests (`--share tests`) | 114 s (1 sim); Demo 35, 35, 37 s | 81 s (3 sims); Demo 31, 32, 32 s | 2 classes (1 run); Demo 3 runs each |
| Skipped unchanged build | full planning + `.xctestrun` | ~14 s and ~5 s less | 1 measurement |
| Shared `compileCache` | 124 s first checkout build | 58 s (a third of the CPU) | 1 measurement |
| Restored Postgres `VACUUM (ANALYZE)` | 220 to 310 ms search | 10 to 30 ms | Same queries |
| One snapshot vs per-row reads | 103 s list-sorting class | 65 s | Included waits + speed (not separated) |

**Notes on the table:**
- **Four, five, or six simulators** (one run each, 300 tests, Mac free): 4 took 387 s wall (1,412 s in tests, 0 failed); 5 took 365 s (1,550 s, 2 failed); 6 took 361 s (1,722 s, 3 failed). Going from 4 to 6 saved 7% wall time while making each test 22% slower and introducing failures. In a later pair, with a faster speed library and the Mac quiet, 5 took 399 s and 4 took 472 s (353 tests, one run each, 0 failed, nothing swapped, CPU 93% and 84% busy). So on 8 fast cores 4 is the safe default, and `{"lanes": 5}` in `~/.cache/ios-slim/config.json` is worth a try if nobody works on the Mac meanwhile. On 4 simulators, a test took ~1.2× as long as on 2.
- **The speed library does little for a small app:** the demo (animations off, `SlimReset`, 4 runs each way in turns, a busy Mac) took 23.2, 23.5, 23.5, 23.1 s of tests with it and 23.8, 24.1, 31.5, 23.7 s without. Something else disturbed the 31.5; without that run it is about 2%. The private app gained more (the table above). These runs are from before the runner's faster start, which is part of `speed` too.
- **Speed A/B caveat:** "Neither" already polled every 0.1 s, ended taps early, and kept the app running (gain over XCTest's 1 s poll isn't in that table). The speed library in that test also kept `URLCache` off disk, which ios-slim no longer changes.
- **Slimming on fixed macOS:** we didn't measure stock there. [simslim](https://github.com/MobAI-App/simslim) measured 2,646 MB vs 688 MB booted on iOS 27.3 with its own service list.
- **Why the app was slow (CPU samples before `speed`):** XCTest reading the screen 25% (~33 ms query, ~48 ms snapshot; 999 looks in 23 tests took 44 of 153 s), Swift protocol conformances 11 to 16%, typing statistics 7.5 to 9.9%, `URLCache` disk writes 5.6%, the app's own code 4.7%.
- **Safety checks (counts, unaffected by Mac load):** layout-change audit saw 270 and missed 2 (both system pop-ups, caught by the 0.3 s fallback; Demo saw 12, missed 0); the conformance table (131,163 entries) had 0 wrong answers in 96,534 known conformances, 5,278,271 random pairs and 34,333 refusals about classes, tuples and functions (a "no" took 0.45 µs vs 390 µs, 9 statistics methods silenced); lost-tap retry repaired 30 of 30 lost taps with 0 false alarms in 1,260 good taps; slowest of 2,489 healthy waits for idle was 1.8 s.
- **New-simulator first boot** (demo test, plain `xcodebuild` except one row-2 simulator): never slimmed ready in 28 s, 3 of 4 launches hung (>15 s); slim from first boot ready in 59–62 s, 7 of 15 hung; full first boot then slim ready in 49–52 s, 0 of 20 hung. ios-slim does the last.
- **ios-slim's own cost (CPU time):** 0.8–1.0 ms/s (12 MB) per waiting job when it looked once a second, and it now looks three times; 2.8 ms/s (26 MB) for the machine guard (`ios_slim/machine.py --watch`); 50 ms once for `ios-slim`; nothing when idle except a `sleep` for the 30-minute off timer.

## History of the private app (measured with older scripts)

A private SwiftUI app with a real local backend per simulator (~250–300 tests; 190 of 266 were UI tests in the 6:31 run; always ran with animations off). Measured with the older scripts ios-slim was extracted from, one full run per line on a shared Mac. Before the 10:38 line, macOS updated to 27.3 (fixing a bug that stopped simulators sharing memory) and test databases moved container runtimes.

| Wall | Sims | Passed | What changed | What else changed |
|---|---|---|---|---|
| 25:33 | 1 | — | Baseline | |
| 12:40 | 2 | — | Second simulator | |
| 11:09 | 2 | 184 | Slimmer simulators | 6 duplicate tests folded, app log off, fewer launches |
| *12:01* | 2 | 206 | *22 more tests* | |
| 10:32 | 2 | 206 | Stillness wait + early tap return | Nothing: same tests, same app |
| 10:05 | 2 | 211 | `exists` stops at first match | Double reset fixed; 5 more tests |
| *10:35* | 2 | — | *More app code* | Summary note only; nearest logged run 638 s beside a compile |
| 9:45 | 2 | 214 | Early absence checks, shared class list | Second DB kept warm; no alert check per touch |
| 8:52 | 2 | 214 | Swipes straight to end | Nothing: same tests |
| *10:38* | 2 | 254 | *40 more tests* | macOS 27.3, new container runtime |
| 6:38 | 4 | 254 | Four simulators | 3 app CPU savings, steadier taps |
| 6:31 | 4 | 266 | 12 more tests | Mac to itself |

- Only two steps were clean (12:01 → 10:32 and 9:45 → 8:52), and each is still one run per side.
- 8:52 was a lucky run (the next three took 555, 546, and 541 s).
- 6:38 → 6:31 shows 12 more tests in the same time, not new CPU savings. In tests/minute, 6:31 did 71% more than 10:38 (266 in 391 s vs 254 in 638 s).

## What is not proven

- **Any other Mac, any other Xcode or iOS, or any app besides `examples/Demo` with this repo's code.**
- **Large suites with this repo's code:** the private app's numbers came from older scripts.
- **Most single-part numbers are one run per side** on a shared Mac.
- **Each part isolated against plain XCTest** (`--without` makes it easy; not yet run).
- **The speed library with `URLCache` left on disk**, as ios-slim now runs it.
- **UIKit, React Native, or Flutter apps:** protocol-conformance savings mainly help SwiftUI.
- **Slimming's memory saving on fixed macOS** (only the slim figure was measured here), **3 vs 4 simulators**, **`compileCache` on another project**, **turning off screen recording alone**, and **flakiness rates before vs after**.
