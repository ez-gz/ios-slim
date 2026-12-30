# Evidence: what was measured, and how far to trust it

For a skeptic, and for whoever adds a measurement. The comparison that matters most is first, then the same on
[another Mac](#another-mac-githubs), [what is not proven](#what-is-not-proven), and the details.
[How ios-slim works](how-it-works.md#every-technique) says what each part does.

- **Unless it says GitHub, a time is from one Mac:** M1 Max (8 fast and 2 slow cores), 32 GB, Xcode 27.3, iOS 27.2 simulators.
- **Mostly one app was timed with this code,** the demo in `examples/Demo`, made with SwiftUI and once more with UIKit. Times of the *private app* are
  from the older scripts that ios-slim grew out of, mostly one run each way while other work ran on the Mac. Read a few percent there as noise.
- **Test time** is the sum of the tests' own durations. **Wall time** is what passes on a clock.

## Against plain Xcode

What somebody who installs ios-slim sees, from the command to the result. `bench/plain.sh 3` ran the demo's 13 UI tests and one unit test in every
way, in turns, three times each on 2026-12-29, after one run each that doesn't count. The app was built already. All 14 passed in every run.
The raw times are in `docs/measurements/`.

| | Wall time | Average | |
|---|---|---|---|
| `xcodebuild test`, on a simulator as Xcode makes it | 197, 194, 191 s | 194 s | |
| … `-parallel-testing-enabled YES`, 2 simulators | 156, 171, 166 s | 164 s | 1.2 times as fast |
| `ios-slim test`, nothing changed in the project (measured later, see below) | 110, 119, 109 s | 113 s | 1.7 times |
| … with `"animations": "off"` and `kit/SlimReset.swift` in the app | 30, 31, 31 s | 31 s | 6.3 times |
| … and on 2 simulators | 23, 23, 23 s | 23 s | 8.4 times |

**The third row is from a second round** an hour later, when another project also ran tests on the Mac. Plain Xcode took 180, 183 and 242 s in it, and
ios-slim with everything on 32, 33 and 32 s. In the first round no other tests ran.

**Why so much?** A UI test mostly waits, and the demo's are typical: launch the app, look for something, tap, look again. Of the 194 s about 160 are
the tests themselves, and ios-slim needs 24 for the same steps. The rest is Xcode's own start and end. Tests that wait little gain less.

**Xcode's parallel testing does better in a long suite.** Here it needed almost a minute to clone and boot its two simulators, in every run, and
then about 100 s for the tests, against 160 on one. `test-without-building` didn't help: 189, 206 and 182 s, one test failed in the second. A suite of
half an hour pays that minute only once. ios-slim keeps its simulators on between runs.

**Under load the gap grows.** While other projects kept the same Mac very busy (load average 250 to 380), three runs each took 266 s and 37 s on
average, on 2026-12-28.

### The same app in UIKit

The scheme `DemoUIKit` has the same screens without SwiftUI, and runs the same 13 UI tests. `SCHEME=DemoUIKit bench/plain.sh 3` ran them in turns on
2026-12-29, while other projects kept the Mac very busy (load average 120 to 270). All passed in every run.

| | Wall time | Average | |
|---|---|---|---|
| `xcodebuild test` | 146, 152, 157 s | 152 s | |
| `ios-slim test`, nothing changed in the project | 129, 103, 125 s | 119 s | 1.3 times as fast |
| … with `"animations": "off"` and `kit/SlimReset.swift` in the app | 28, 27, 27 s | 27 s | 5.6 times |

Unchanged it gains less than the SwiftUI app, probably because the faster answers about conformance help SwiftUI most.

## Three agents, three apps

What several coding agents on one Mac get. Three start their tests at the same moment, each in its own copy of another app: the demo, the demo in
UIKit, and 19 tests of `examples/Controls`. `bench/agents.sh` ran every way three times in turns on 2026-12-29, after one run each that doesn't
count. No test failed in any of these runs. Average seconds until an agent has its result:

| | SwiftUI demo | UIKit demo | Controls | All three | The last one |
|---|---|---|---|---|---|
| `xcodebuild test`, a simulator each | 182 | 159 | 372 | 237 | 372 |
| … on slim simulators | 166 | 151 | 341 | 219 | 341 |
| `ios-slim test`, nothing changed in the projects | 113 | 110 | 186 | 136, 1.7 times as fast | 186 |
| … with `"animations": "off"`, and the reset in both demos | 31 | 29 | 104 | 55, 4.3 times as fast | 104 |

- **A simulator each is what a tool gives that only lends simulators,** and slim ones are what simslim makes. Neither tool ran here: the first two
  rows are `xcodebuild` on such simulators, without the time those tools need themselves.
- **Controls gains less** because it has no `kit/SlimReset.swift` and is launched for each test, as most projects are at first.
- **When nobody shares the simulators out,** agents end up on the same one. All three on one simulator with `xcodebuild test`: 25 of 45 UI tests
  failed, and 27 the second time, because the apps push each other off the screen. Every one of them passes alone.

Three simulators as Xcode makes them load a Mac for a long time after their first boot: about 390 of their services were waiting for the two slow
cores. The three slim ones, idle at that moment, had none. All six were on during every run. Another project ran one short test in the second round.

## More simulators

How much does a second simulator bring, or a sixth? `bench/scale.sh` ran the 71 tests of `examples/Controls` on one to six, once each, in the night of
2026-12-30. Nothing else ran but two idle simulators. Every simulator was off at the start, so each time has the boots in it. Seconds from the command
to the result:

| Simulators | Xcode's parallel testing | ios-slim, nothing changed | ios-slim, animations off | Memory free at the lowest: Xcode | ios-slim |
|---|---|---|---|---|---|
| 1 | 1,203 | 665 | 549 | 60% | 61% |
| 2 | 682 | 360 | 298 | 56% | 62% |
| 3 | 585 | 268 | 222 | 51% | 59% |
| 4 | 509 | 222 | 185 | 49% | 57% |
| 5 | 510 | 203 | 175 | 42% | 56% |
| 6 | 468 | 200 | 176 | 41% | 59% |

No test failed and nothing was swapped in any of the 18 runs. The app was launched for every test, also with ios-slim.

- **Two simulators with ios-slim were faster than six with Xcode:** 360 and 298 s against 468 s.
- **The lead grows with the simulators:** from 1.8 to 2.3 times as fast with nothing changed, and from 2.2 to 2.7 with the animations off.
- **After the fourth there is little left, for both.** From four to six Xcode took 8% less time and ios-slim 10% and 5%. With one run each that can
  be chance.
- **It isn't the memory that ends it** on this Mac with 32 GB. Six simulators as Xcode makes them left 41% free, and six slim ones 59%. Slim ones
  should help more on a Mac with less, but nobody has measured that.
- **It is partly the CPU:** a test took 24% longer on six simulators than on one with Xcode, and 17 to 19% with ios-slim.
- **ios-slim opens them faster since:** in these runs it opened one after the other, and the sixth was ready after 100 s of the 200.
  [Opening several simulators](#opening-several-simulators) has the times now.

**One simulator's memory,** five minutes after its boot, one measurement: 2,145 MB as Xcode makes it, 869 MB slim (216 processes against 106).

## Opening several simulators

A simulator boots in 4 to 5 s on a quiet Mac. ios-slim opened the next one only after the first test on the one before had begun, another 13 to 50 s.
Since 2026-12-30 it opens all that fit, two boots at a time. The same 71 tests, the old and the new way in turns, every simulator off at the start,
nothing else running but five idle simulators:

| | Seconds in all, each run | Average | The last simulator ready after |
|---|---|---|---|
| 6 simulators, one after the other | 207, 200 | 204 | 176, 138 |
| 6 simulators, two boots at a time | 173, 173 | 173 | 80, 75 |
| 4 simulators, one after the other | 208, one run | | 67 |
| 4 simulators, two boots at a time | 204, one run | | 43 |

- **Not all at once.** With six boots together the CPU was 99% busy and the first simulator was ready after 37 s, not 3. The whole suite took
  177 s that way and 179 s one after the other, one run each, so it gained nothing.
- **One, two or three at a time?** One took 173 and 176 s, two 173 and 173 s, three 182 and 184 s.
- **Ready isn't the end of a boot.** iOS goes on starting services: 79 s of CPU time in a simulator's first 25 to 30 s, a third of this Mac. That is
  why the first tests start later when several boot, and why four simulators gain less than six.
- **On six simulators a test fails by chance now and then,** with one or three boots at a time in one run of two each: a swipe or a tap that the app
  didn't take in time. That was so [before](#four-five-or-six-simulators).
- ios-slim keeps simulators on for half an hour, so a run soon after another has no boots in it.

## Step by step, on the same simulator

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

## Does it find the same bugs?

`bench/bugs.sh` plants one bug at a time in a copy of the demo, such as a save that isn't kept or a crash on a tap. It runs the 13 UI tests with
Xcode's timing (`--without all`) and with everything on (`--animations off`), and compares which tests failed. The six whose names begin with `good`
are odd but not wrong, so nothing should fail there. The first line of each patch in `bench/bugs` says what it does.

**Of 11 bugs, Xcode's timing found 11 and ios-slim 10. Of the 6 oddities, each failed 2 that are fine.** The tests took 24 to 39 s with ios-slim, and
156 to 181 s with Xcode's timing.

| Bug | Failed with Xcode's timing | Failed with ios-slim | Xcode | ios-slim | |
|---|---|---|---|---|---|
| crash | BookUITests/testRemove | BookUITests/testRemove | 164 s | 29 s | same |
| dead-button | BookUITests/testMarkAsRead | BookUITests/testMarkAsRead | 181 s | 30 s | same |
| first-tap-called-off | BookUITests/testMarkAsRead | nothing | 170 s | 25 s | DIFFERENT, Xcode is right, and ios-slim names a lost tap |
| first-tap-dismisses | BookUITests/testKeep, BookUITests/testMarkAsRead, BookUITests/testRemove | BookUITests/testKeep, BookUITests/testMarkAsRead, BookUITests/testRemove | 165 s | 39 s | same |
| invisible-layer | SettingsUITests/testAbout, SettingsUITests/testHideAuthors | SettingsUITests/testAbout, SettingsUITests/testHideAuthors | 174 s | 30 s | same |
| list-not-reloaded | AddUITests/testAddABook, BookUITests/testRemove | AddUITests/testAddABook, BookUITests/testRemove | 169 s | 29 s | same |
| row-after-12-s | SettingsUITests/testAbout | SettingsUITests/testAbout | 167 s | 30 s | same |
| save-not-kept | AddUITests/testAddABook | AddUITests/testAddABook | 162 s | 26 s | same |
| sheet-stays | AddUITests/testCancelAddsNothing | AddUITests/testCancelAddsNothing | 156 s | 29 s | same |
| stays-disabled | AddUITests/testAddABook | AddUITests/testAddABook | 162 s | 28 s | same |
| wrong-number | BrowseUITests/testOpenABookAndGoBack | BrowseUITests/testOpenABookAndGoBack | 168 s | 30 s | same |
| good-button-jumps | nothing | nothing | 159 s | 24 s | same, and ios-slim names a lost tap |
| good-button-slides | SettingsUITests/testAbout | nothing | 158 s | 24 s | DIFFERENT, ios-slim is right |
| good-covered-2-s | SettingsUITests/testAbout | SettingsUITests/testAbout | 167 s | 31 s | same, not as planted, and ios-slim names a lost tap |
| good-enabled-late | nothing | nothing | 162 s | 25 s | same |
| good-endless-animation | nothing | nothing | 156 s | 24 s | same |
| good-reset-forgets | nothing | AddUITests/testCancelAddsNothing | 161 s | 24 s | DIFFERENT, Xcode is right |

- **`first-tap-called-off`, the bug that ios-slim let pass:** a button whose first tap does nothing. ios-slim
  [makes a lost tap again](how-it-works.md#a-lost-tap-is-made-again), and its report names the tap, so read that line.
  `setenv("IOS_SLIM_ONE_TAP", "1", 1)` in a test forbids it.
- **`good-reset-forgets`, a false alarm of ios-slim:** the app [starts over instead of launching](how-it-works.md#starting-over-instead-of-launching),
  so what its own reset forgets reaches the next test.
- **`good-button-slides`, a false alarm of Xcode:** XCTest taps where the button was. ios-slim waits until it is still.
- **`good-covered-2-s`, a false alarm of both:** XCTest says that the button can be hit, though a SwiftUI view covers it. ios-slim
  [waits for a covered button](how-it-works.md#waiting-for-a-covered-button) only if XCTest sees that it is covered.

## Does it handle every control?

`examples/Controls` has 63 screens and 71 UI tests of common controls and gestures, in UIKit and SwiftUI: menus, pickers, sliders, steppers, swipe
actions, sheets, popovers, pull to refresh, drag and drop. Each screen counts what happened, so a tap that is lost or made twice shows. One simulator,
2026-12-29, one run each, launching the app for every test:

| | Passed | The tests took |
|---|---|---|
| Xcode's timing (`--without all`) | 64 of 71 | 1,168 s |
| ios-slim, nothing changed | the same 64 | 680 s |
| … with `"animations": "off"` | 63 | 630 s |
| … after the repairs below | 71 | 585 s |

**Unchanged, nothing failed that passes with Xcode.** The seven were faults of the tests, such as a stepper stretched so wide that "Increment" was
over an empty place. Repaired, they passed all three ways.

**With the animations off both slider tests failed, and that was ios-slim's fault:** on iOS 27 a slider reports the end of a drag at the end of an
animation. The animations are on now while a finger is on a slider, and for a second after. 12 of 12 passed since.

## Crashes on other simulators

Does a crash on one simulator fail the tests on another? `bench/crashes.sh` runs 13 UI tests of `examples/Controls` on one simulator, and meanwhile
kills the same app with `SIGABRT`, on another simulator or on the tests' own. One run each, 2026-12-29, load average 34 to 160:

| | Crashes | Tests failed |
|---|---|---|
| Without ios-slim's libraries (`--without all`), crashes on another simulator | 22 | 13 of 13 |
| ios-slim, crashes on another simulator | 78 | 0 of 13 |
| ios-slim, crashes on the tests' own simulator, 4 s apart | 3 | 2 of 13, as they should |
| ios-slim, the tests' own app killed as soon as it is there | 3 | 2 of 13, as they should |

Far more crashes than real life has, so it shows what can happen, not how often. An app on another simulator that lives for less than a quarter of a
second is not seen, and can still fail a test. [How it works](how-it-works.md#crashes-on-other-simulators-dont-count).

## Another Mac: GitHub's

GitHub's `macos-26` runner is a virtual Mac with 3 cores and 7 GB, with Xcode 26.6 and iOS 26.5. The same script ran there twice on 2026-12-29, three
rounds each, 0 failed ([first log](https://github.com/ez-gz/ios-slim/actions/runs/52476724941), [second
log](https://github.com/ez-gz/ios-slim/actions/runs/52485137798)):

| | Wall time | Average | |
|---|---|---|---|
| `xcodebuild test` | 389, 251, 248, 330, 347, 250 s | 303 s | |
| `ios-slim test`, nothing changed in the project | 351, 216, 178 s, only in the second | 248 s | 1.2 times as fast |
| … with everything on | 94, 124, 104, 107, 139, 135 s | 117 s | 2.6 times |

These machines vary a lot from minute to minute. With 3 cores much of the time is work, not waiting, and ios-slim saves mostly waiting. The large
gain there is that the app is launched once.

Every change to ios-slim runs there: its unit tests, the demo, and the check of the speed library against the Swift runtime, with 0 wrong in
2,387,387 random pairs and 56,489 conformances. One part is left out, [a search](how-it-works.md#a-cheap-search-of-libraries) that iOS 26.5 doesn't
have. The same steps passed once on the `xcode-27` runner, with Xcode 27.3 and iOS 27.2 ([the
log](https://github.com/ez-gz/ios-slim/actions/runs/52468313714/job/162313611728)).

## What is not proven

- **That it is faster on a Mac, Xcode or iOS not named here,** or, with this code, in any app but the examples.
- **What it gains in a large suite.** The private app's numbers are from the older scripts, not from this code.
- **That it finds every bug that plain Xcode finds.** [The check](#does-it-find-the-same-bugs) is 17 patches in one small app, run once each. A bug
  that shows up one time in twenty, or in a slow backend, isn't among them.
- **How it does beside other tools that share or slim simulators.** [Three agents](#three-agents-three-apps) were timed on such simulators, not with
  the tools themselves.
- **How it compares with Xcode's own parallel testing in a suite of hundreds.** The longest compared has [71 tests](#more-simulators).
- **What each part gains alone** over plain XCTest. `--without` makes it easy to measure; nobody has.
- **That tests are less flaky, or more.** Nobody counted before and after.
- **That slim simulators let a Mac with 8 or 16 GB run more of them.** Measured only with 32 GB, where [memory wasn't the limit](#more-simulators).
- **React Native and Flutter apps.** Nobody has timed one.
- Smaller gaps: the compile cache in a second project, screen recording off by itself, and the speed library without
  the `URLCache` change that its first measurement had.

## Measure it on your own project

```
PROJECT=/path/to/app bench/run.sh 4 MyAppUITests
```

It runs those tests the four ways of [the second table](#step-by-step-on-the-same-simulator), in turns, on one slim simulator, and compares them. On
the demo a round takes ~7 minutes. Keep other heavy work off the Mac. The logs stay in `bench/results/<date>`.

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
| Five services that restart (the list has three of them now) | ~25 starts a minute, 0.15 core | 0 | Once, one simulator |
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
| Stillness at the tap point | 185 s settling | 96 s | [Private project, 353 UI tests](lessons.md#what-didnt-work), not this code |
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
took 399 s and 4 took 472 s (353 tests, one run each, 0 failed, nothing swapped, CPU 93% and 84% busy). On four simulators a test took ~1.2 times as
long as on two.

**The sixth isn't worth it.** Two runs each in turns, 2026-12-29, 355 tests, nothing else on the Mac: 5 took 349 and 347 s, 6 took 325 and 330 s. That
is 6% less, but of all four runs with six on that day three had a failure by chance, and of four with five none. The limit was the CPU, 88% busy with
five and 95% with six. Memory wasn't: 39% was free at the lowest.

**With many small jobs the fifth is worth more.** The 655 jobs that several agents gave the older scripts' queue in a day, played back: 287 minutes of
waiting with four simulators, 27 with five, 3 with six.

So on 8 fast cores four is the safe default, and `{"lanes": 5}` in `~/.cache/ios-slim/config.json` is worth a try if nobody works on the Mac
meanwhile.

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
