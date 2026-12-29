# How ios-slim works

For whoever maintains ios-slim, for a coding agent that wants to improve it, and for a skeptic of the libraries it loads. Skeptics
start at [why a run can be believed](#why-a-run-can-be-believed); who wants it faster, at [every technique](#every-technique) and at
[what didn't work](lessons.md). To use it, read the [README](../README.md).

UI tests on a simulator are slow for three reasons:

1. **Too few simulators at once.** Each takes gigabytes. Two agents that both start tests don't know about each other, and the Mac
   swaps or stops answering. ios-slim has one queue for everybody, and opens simulators while the Mac has room.
2. **The simulator does work nobody asked for:** news, Siri, widgets, statistics. ios-slim turns that off before it boots.
3. **The tests mostly wait.** Many launch the app in every test (~6 s), XCTest's wait looks once a second, and every tap has a
   pause. ios-slim loads a library into the app and one into the test runner, which replace the waiting with signals.

With only the first two solved, a Mac at full load runs tests that sleep. With only the third, agents fight over simulators.

**Words.** A *lane* is one simulator, its number, and what your project starts for it, such as a backend. A *class* is a test class,
the piece of work that lanes share. A *turn* is a named lock that one command on the Mac has at a time, such as `build`. A *job* is
one caller that wants lanes, and a *session* is whose job it is. A *stock run* is `ios-slim test --without all`.

## Parts

```
ios-slim test ──▶ runner ──▶ queue ──▶ machine          ios-slim run -- COMMAND ──▶ queue
                   │ for each lane
                   ▼
                 slim simulator, your lane.up, xcodebuild ─┬─ your app      + inject/app, inject/speed
                                                           └─ test runner   + inject/runner
```

[AGENTS.md](../AGENTS.md) says what each file is for.

## The queue

There is no server. The state is one JSON file behind a lock. Every command takes the lock, removes callers that are gone, decides
who is next, saves, and lets go. A job *is* its process (pid and start time), so a killed agent needs no cleanup. Its `xcodebuild`
is stopped within 3 s, and its lanes are lent again after 5.

The rules, in order:

1. A job with no lane comes before one that wants another.
2. Then the session that has used the least lane time lately. That time halves every hour. Ten runs of one agent count as one agent.
   A session is `IOS_SLIM_SESSION`, or the id that Claude Code or Codex sets, or else the folder.
3. When somebody has none and none is free, the session holding the most gives one back **at the end of a test class**, never its
   last. With `"share": "tests"` it is at the end of a test. Nothing is killed for fairness.
4. A new lane opens only while the Mac has room, one at a time: booting is the heavy part. If none is open and the Mac is only busy,
   not in trouble, the first one opens after two minutes all the same.
5. Of the free lanes a job gets the one its project used last: the backend there is probably still right.

Half an hour after the last job a `sleep` that was left behind shuts the simulators down (`"off"`). It never touches one that
somebody has, or one you named in `"devices"`.

## What keeps the Mac alive

- **Room for one more** means 8% of the CPU idle, 20% of memory free, a screen that answers, no frozen process (`"idle"`, `"free"`).
- **At most** one lane for every two fast cores or 6 GB, whichever is less (`"lanes"`).
- **Below 15% free memory** only one is lent, and runs with several give them back one by one.
- **A guard beside each `ios-slim test`** reads the Mac every 5 s. After three bad readings in a row (critical memory pressure, under
  10% free, a screen that takes 2 s) it stops one run, and the others go on if that was enough. `ios-slim run` has no guard.
- **A frozen process stops every run.** Four hangs of one Mac were a macOS bug, not load: a process stuck half way through starting.
  Whatever asks about it sticks too, and the Mac panics 6 to 30 minutes later with its CPU mostly idle. So the guard asks about
  every process from a child of its own. No answer in 20 s is the sign. Only a restart helps, and the warning leaves time to save.

`ios-slim doctor` shows the readings and the runs that were stopped. [The load average decides
nothing](lessons.md#signals-that-mislead).

## The runner

**Build** (`ios_slim/build.py`). If no file in the git repository, setting or Xcode version changed, it goes straight to the tests. Otherwise it takes the `build` turn. Lanes
are asked for after the build, so a build never holds a simulator. A checkout has one run at a time: a second build would replace
the app under test.

**Share** (`ios_slim/runner.py`). Each lane gets the whole list of classes and takes the next one when it is free. A run asks for one lane per 45 s of
tests, because starting one costs about 15 s, or per 25 s when tests are shared. The first run of a suite, whose length nobody
knows, asks for all. Unit tests go to the first lane.

**Stall** (`ios_slim/lane.py`, `xclog.py`). It reads the log as it grows. Silence of 20 s while XCTest waits for the app to be idle, or of 30 s inside a UI test
(`"silence"`; the first limit is two thirds of it), is a stall. A unit test may be silent for its `"allowance"` (180 s) and 30 s more.
ios-slim takes a picture, and the test gets one more try, which the report names. Not if it had already failed, with `--repeat`, or in a
test plan with several configurations: what passed in one of them would be left out of the others.

**Verdict** (`ios_slim/report.py`). It comes from each test's own line, [never from the last summary](lessons.md#signals-that-mislead). The run fails if

- a test failed, crashed, or started and never ended;
- a class ran only partly or not at all. The library in the runner first says every class and its number of tests, and these are
  counted off. A stock run has no library, so it lacks this check;
- a test you named didn't run, no test ran, or all were skipped. Xcode says nothing about a misspelled Swift Testing name.
  The full names come from Xcode's result bundle. If it can't be read, ios-slim warns and checks short names in the log;
- `xcodebuild` says it failed though no test did;
- the runner crashed three times, three lanes didn't come up, or `"timeout"` was reached.

## Contracts

Other code may rely on these. Everything else can change, `ios-slim --json` too.

- **The last line** of `ios-slim test` on stdout is `RESULT: passed` (exit 0), `failed` (1), `not run (REASON)` (2) or
  `not finished (stopped by a signal)` (143 or 130; it ends in `; the reason is above)` if the guard did it), with nothing after it.
  With `--build` it is `RESULT: built (no test was run)` (0).
- **The run's folder**, `.ios-slim/runs/<run>/`, has `result.json`, `junit.xml`, a `lane-N.log` for each lane, and `failures/`.
- **`ios-slim run -- COMMAND`** gives the command `$SIM_UDID` and `$IOS_SLIM_LANE`, and returns its exit code.
- **`lane.up`** in `.ios-slim.json` is any command. It gets the same two variables, and may append `NAME=value` lines to the file
  `$IOS_SLIM_ENV`: they reach the app and the tests on that lane. `lane.down` runs when the lane has been unused for `lane.idle`
  seconds.

Inside ios-slim:

- **The class list** is a folder. `order` has `Target/Class` lines, longest first by last time's durations. A runner takes a class
  by creating a file of that name in `taken`; the kernel lets one win (`O_EXCL`). If tests are shared, each has a file there too,
  and `tests/` says which a class has. A file `yield-N` asks for a lane back, and the runner that removes it is the one that goes.
- **The app and the test runner** talk through files in `/tmp/ios-slim-<uid>/<simulator id>/`, which both see because a simulator shares
  the Mac's file system. Darwin notifications say "look". The count of the app's layouts is memory that both have.
- **The test runner tells `xclog.py`** things in lines that begin with `ios-slim: `, such as `ios-slim: class App/Login 4` and
  `ios-slim: gave way`.

## Why a run can be believed

Speed that hides a failure is worse than none. The tests are yours, unchanged, on Apple's simulator, run by Apple's `xcodebuild`.

- **The libraries exist only in that run.** The run's copy of the `.xctestrun` file names them. Your project has no package, import
  or build setting of ours, a release build can't contain them, and nothing on the Mac is patched. Real devices are never involved.
- **They replace private methods, and check first.** Each must exist and have the types it was written for (`inject/Shared.swift`,
  `method`). If not, that part stays out, the end of the run names it (`these speedups don't fit this Xcode or iOS and were left
  out`), and the tests run at Apple's speed there.
- **That doesn't catch a method that looks the same and does something else.** For that there are audits.
  `IOS_SLIM_CHANGES=audit ios-slim test` compares the layout signal with looking every 0.1 s. `inject/speed/check.sh` compares the
  speed library, which also replaces two functions of the Swift runtime, with that runtime. ios-slim runs the second by itself, once
  for each build of the libraries and iOS, and the speed library stays off until it has passed.
- **What it repairs, it reports:** a stalled test that passed the second time, and every tap made twice.
- **One run answers "is it ios-slim?"** `--without all` loads no library, changes nothing in the `.xctestrun` file but what your
  `lane.up` passes on, and uses one lane. What still differs from Xcode: the simulator is slim (`--without all,slim` changes that
  too), stalls are watched for, and the build is for one processor type and skipped if nothing changed.

## Every technique

Most were measured in *the source suite*, 250 to 300 tests of a private app, most of them UI tests, with the scripts ios-slim grew
out of. The *demo* is `examples/Demo`, 13 UI tests, timed with this repo's code. All on one M1 Max. [evidence.md](evidence.md) has
the conditions of each. The demo as a whole: 148 s as Xcode runs it, 105 s with nothing changed in the project, 90 s with animations
off, 24 s when it also starts over instead of launching. Four runs of each.

"One run each way" means just that: a difference of a few percent there is noise. "Off with" is what follows `--without`, unless it
says otherwise.

| Technique | Gain | How sure | Where | Off with |
|---|---|---|---|---|
| **The simulator** | | | | |
| [Services off before the boot](#services-off-before-the-boot) | 208 processes, 9.0 GB to 113, 3.8 GB | One measurement, on a macOS with a memory bug | `ios_slim/slim.py` | `slim` |
| [The log service off](#the-log-service-off) | 2.2 of the 10.9 s of CPU that services used in a minute of tests | One measurement | `ios_slim/slim.py` | `slim` |
| [Services that restart for ever](#services-that-restart-for-ever) | 0.15 core a simulator | One measurement | `ios_slim/slim.py` | `slim` |
| [Stopping what comes back](#stopping-what-comes-back) | ~30 s a simulator and run | Seen before the change, not timed after | `ios_slim/slim.py` | `slim` |
| **The run** | | | | |
| [As many simulators as fit](#as-many-simulators-as-fit) | 638 s on two, 398 s on four | One run each way; three other savings came with it | `ios_slim/core.py`, `queue.py`, `machine.py` | `--lanes 1` |
| [One list of classes](#one-list-of-classes) | Lanes end 11 s apart, was up to 60 s | One run | `inject/runner/Suites.swift` | `--lanes 1` |
| [Help with the last classes](#help-with-the-last-classes) | Two classes 114 to 81 s; demo 36 to 32 s | One run each way; three each way | `inject/runner/Suites.swift` | off unless `--share tests` |
| [No log stream, no film](#no-log-stream-no-film) | 155 to 135 s | One run each way; the film not measured | `ios_slim/xctestrun.py` | `all` |
| [Starting and ending at once](#starting-and-ending-at-once) | ~15 s at the start, 15 to 30 s at the end | Read from one run, not timed apart | `ios_slim/slim.py`, `lane.py` | – |
| [Stalls end early](#stalls-end-early) | A stall costs ~20 s, was up to 180 s | Limit checked against 2,489 healthy waits | `ios_slim/xclog.py` | – |
| [Watching without small programs](#watching-without-small-programs) | ~160 process starts a second to none | Counted; CPU not measured | `ios_slim/lane.py`, `queue.py` | – |
| [Nothing for Spotlight](#nothing-for-spotlight) | Less work beside the tests | Not measured | `ios_slim/runner.py` | – |
| **The test process** | | | | |
| [Waits that look when the screen changes](#waits-that-look-when-the-screen-changes) | 187 to 177 s, against a wait that already looked every 0.1 s | One run each way, 15 tests | `inject/runner/Waits.swift`, `inject/app/Changes.swift` | `waits` |
| [`exists` stops at the first match](#exists-stops-at-the-first-match) | 44 to 14 ms a check | Averages; 89 answers compared, all equal | `inject/runner/Waits.swift` | `waits` |
| [Tap when the screen is still](#tap-when-the-screen-is-still) | Pauses before taps 221 to 94 s a suite | One full run, against a fixed pause | `inject/app/Stillness.swift`, `inject/runner/Taps.swift` | `taps` |
| [A tap ends when it is handled](#a-tap-ends-when-it-is-handled) | With the one above, suite 721 to 632 s | One run each way, same 206 tests | `inject/app/Touches.swift`, `inject/runner/Taps.swift` | `taps` |
| [A lost tap is made again](#a-lost-tap-is-made-again) | 30 of 30 lost taps repaired, 0 false alarms in 1,260 | Counted | `inject/app/Lost.swift`, `inject/runner/Taps.swift` | `taps` |
| [Waiting for a covered button](#waiting-for-a-covered-button) | Fewer false failures | Two cases tried, no count | `inject/runner/Taps.swift` | `taps` |
| [A label that comes late](#a-label-that-comes-late) | One false failure less | Seen once | `inject/runner/Labels.swift` | `taps` |
| [Idle without the animations report](#idle-without-the-animations-report) | Avoids a hang of a minute, seen in every other full run | Not measured | `inject/runner/Waits.swift` | on only with animations off |
| [Evidence and costs](#evidence-and-costs) | A rerun saved for each failure | Not measured | `inject/runner/Suites.swift`, `Costs.swift` | `all` |
| [A runner without accessibility](#a-runner-without-accessibility) | 5.0 to 2.5 s from the start of `xcodebuild` to the first test | Six each way, in turns | `inject/runner/Start.swift` | `speed` |
| **The app process** | | | | |
| [A swiped list goes to its end](#a-swiped-list-goes-to-its-end) | Suite 585 to 532 s; 30 to 44 s is the fairer figure | One run each way, same 214 tests; three later runs | `inject/app/Touches.swift` | `scroll` |
| [Fast answers about conformance](#fast-answers-about-conformance) | With the next one, 187 to 165 s; then 16% less app CPU (238 to 201 s) from a table in place of a filter | One run each way, 15 tests; two each way, 19 tests | `inject/speed/conformances.c` | `speed` |
| [No typing statistics](#no-typing-statistics) | See above; was 7.5 to 9.9% of the app's CPU | Samples of the app's CPU | `inject/speed/quiet.m` | `speed` |
| [Cheaper looks at the screen](#cheaper-looks-at-the-screen) | 35 to 24.5 ms a look | One measurement | `inject/speed/looks.m` | `speed` |
| [A cheap search of libraries](#a-cheap-search-of-libraries) | 0.76 to 0.002 ms a repeated search | One measurement | `inject/app/Libraries.swift` | `speed` |
| **The build** | | | | |
| [No build when nothing changed](#no-build-when-nothing-changed) | ~14 s and ~5 s a run | One measurement each | `ios_slim/build.py` | – |
| [One build at a time, outside the lanes](#one-build-at-a-time-outside-the-lanes) | A build (~53 s) holds no simulator | Not measured | `ios_slim/build.py`, `queue.py` | – |
| [A compile cache for all checkouts](#a-compile-cache-for-all-checkouts) | A new checkout's first build 124 to 58 s | One measurement, one project | `ios_slim/build.py` | off unless `"compileCache"` |
| **The project's side** | | | | |
| [Starting over instead of launching](#starting-over-instead-of-launching) | ~5.3 s a test; demo 90 to 24 s | Four runs each way | `kit/SlimReset.swift`, both `Session.swift` | `session` |
| [Animations off](#animations-off) | Demo 105 to 90 s; 42 to 26 s when it starts over | Four each way; two each way | `inject/app/Start.swift` | off unless `--animations off` |
| [Work on the Mac, asked for by a test](#work-on-the-mac-asked-for-by-a-test) | ~20 s a class to ~0.3 s | One look each | `kit/SlimHost.swift`, `ios_slim/backend.py` | leave out `"request"` |
| [A backend for each lane, kept warm](#a-backend-for-each-lane-kept-warm) | 33 to 40 s a run to 6 s | Before and after, that project's own script | `ios_slim/backend.py` | leave out `"lane"` |

**`taps` leaves out the fast waits too.** They return as soon as an element is there, when it may still be sliding into place.
Without the part that then lets the screen settle, the next tap is lost.

### Services off before the boot

A simulator runs most of what an iPhone runs. Turning services off with `launchctl` afterwards costs a boot, some 80 calls and a
restart. The simulator's `launchd` reads which are off from a file, `disabled.plist` under `/private/var/tmp`, so ios-slim writes
that first. The idea and part of the list are [simslim](https://github.com/MobAI-App/simslim)'s. 89 are off now, 68 when it was
measured. ios-slim reads which frameworks the app links and leaves on what they need, for all projects that share the simulators. A
slim boot took 6 s. On a macOS without the memory bug a slim simulator took 482 MB, and 850 MB after three minutes; we have no stock
figure there. **Can go wrong:** an app reaches a service without linking its framework. `"keep"` leaves groups on, and
`ios-slim slim --list` names them. If the file's format changes, ios-slim leaves it alone and says so. `simctl erase` keeps the file
and `simctl clone` loses it. The very first boot [has to have everything on](lessons.md#what-didnt-work). **Without ios-slim:**
simslim.

### The log service off

`diagnosticd` takes every log line in the simulator and passes it to the Mac's own, for nobody. With it off, the Mac's `diagnosticd`
fell from 0.15 core to about 0. **Can go wrong:** `log stream` shows nothing (`log show` works). `"keep": ["logging"]` brings it
back. Each log line now asks `launchd` for the missing service, 2 to 3% of a core during tests. **Without ios-slim:**
`xcrun simctl spawn UDID launchctl bootout system/com.apple.diagnosticd`, after each boot.

### Services that restart for ever

Five services find nothing to do in a simulator, quit, and are started again every 10 s: about 25 program starts a minute for each
simulator that is on. Another iOS will have others. To find them, list the simulator's processes ten times a second for a minute,
and count the new ones.

### Stopping what comes back

iOS turns some services on again while it is used, and a few aren't governed by the file. ios-slim asks `launchd` what is *running*
and stops those with `launchctl bootout`. Restarting the simulator for them had cost every run 30 s.

### As many simulators as fit

A UI test mostly waits, so one simulator leaves most of a Mac idle. [The queue](#the-queue) says how many open. The gain ends
somewhere: on eight fast cores [a fifth and a sixth](evidence.md) saved 7% together, each test took 22% longer, and tests began to
fail. Three was never timed against four. **Can go wrong:** tests that are only just fast enough fail, and tests that share a
database break each other. **Without ios-slim:** `xcodebuild -parallel-testing-enabled YES`, for one run.

### One list of classes

Dividing classes beforehand needs their durations, which change with the load, so one simulator sat idle at the end. Now each runner
is given every class and takes the next. Old durations only decide the order, longest first, where a mistake costs little. **Can go
wrong:** which classes share a simulator changes from run to run, so a test that leans on another class fails one day. Four classes
did. UI tests written with Swift Testing don't go through XCTest's suites; a run that has some stays on one simulator. **Without
ios-slim:** Xcode's parallel testing shares classes the same way.

### Help with the last classes

A class belongs to one lane, so a run of two classes uses two, however many are free. With `"share": "tests"` a lane with no class
left helps with one that is still going, from its last test, while its owner comes from the front. A new lane is opened only for a
class with four tests waiting; fewer are over before it is there. The whole demo gained nothing, because its classes end together.
**It is off by default** because it changes the order inside a class, which Xcode never does. `ios-slim test --backwards` finds the
tests that mind: seven in the source suite. `class func setUp()` runs once more in each lane that helps.

### No log stream, no film

During a UI test Xcode streams the app's system log to itself, 60% of a core, and films the screen. ios-slim sets
`OS_ACTIVITY_MODE=disable` and asks for screenshots instead. **Can go wrong:** `os_log` and `Logger` lines are missing from the
output; `print` works. To have them, let `lane.up` write `OS_ACTIVITY_MODE=default` to `$IOS_SLIM_ENV`. **Without ios-slim:** the same
edit in the `.xctestrun` file that `build-for-testing` makes.

### Starting and ending at once

`xcodebuild` shuts down a simulator that it booted itself, so ios-slim boots it and leaves it on. After the last summary ios-slim
stops `xcodebuild` after 3 s of silence, or 60 s if it needs the result bundle to check a Swift Testing name.
Xcode's diagnosis after a failure, which took minutes, is off. **Can go wrong:** simulators keep their memory for half an hour.
`ios-slim off` ends that. **Without ios-slim:**
`xcrun simctl bootstatus UDID -b`, and `-collect-test-diagnostics never`.

### Stalls end early

If the app never becomes idle, each tap waits 60 s until the test's limit ends it. A system alert is the usual cause. The slowest of
2,489 healthy waits for idle took 1.8 s, so 20 s is safe. A runner that crashes in every test is started again each time, ~18 s
apiece: 27 times in 9 minutes, once. So three crashes end it. **Can go wrong:** a UI test that is silent for 30 s on purpose; raise
`"silence"`. **Without ios-slim:** `-test-timeouts-enabled YES -default-test-execution-time-allowance 60` limits the damage.

### Watching without small programs

The first runner was a shell script. With four simulators its loops started ~120 processes a second and its queue ~40 more, enough
for the queue to find the Mac too busy for another simulator. Now one process reads each log from where it stopped and sleeps in the
kernel (`kqueue`); whether a process lives is one kernel call. **Can go wrong:** that call's structure is read by position. If the
kernel gives less than expected, the caller counts as alive, so a doubt never takes a simulator away.

### Nothing for Spotlight

Spotlight reads every file that grows, and a test log grows every 0.3 s. We put files in several places and asked `mdfind`: those in
a folder whose name begins with a dot weren't found. `.noindex` worked in one place of two, `.metadata_never_index` in none. So
everything is in `.ios-slim`. **Without ios-slim:** `-derivedDataPath .build/…`.

### Waits that look when the screen changes

`waitForExistence` looks about once a second, so it costs a second even for what is already there. In an early full run 217 such
waits were a third of the test time. Looking more often costs the app 30 to 50 ms a look, mostly to find what the last look found.
So the app counts its layouts in memory both processes have. After a look that found nothing the test waits for that number to
change, at least 0.05 s and at most 0.3 s. Looks fell from 490 to 394. Against XCTest's own waits the gain is larger, but it was
only measured with everything else, in the demo. **Can go wrong:** something appears without a layout. An audit saw 270 announced
and 2 missed, both a system pop-up, which the look at 0.3 s found. **Without ios-slim:** a helper that checks `exists` every 0.1 s
gets most of it. Then let the screen settle before the next tap.

### `exists` stops at the first match

`app.buttons["save"].exists` walks the whole screen in case a second one matches. For "is there any", `.firstMatch.exists` gives the
same answer, also when you write it yourself. Something absent still costs a full walk. A tap on a query with two matches still
fails.

### Tap when the screen is still

A tap on a button that is still sliding is lost. XCTest's slow waits hide this. A fixed pause of 0.3 s after each wait works, and is
nearly always too long. So the test asks the app, which answers when for three frames nothing has moved by a point, no screen is
coming or going, no list coasts and the keyboard is at rest. It waits 0.3 s at most, since a spinner never stops, or 1.5 s for a
sheet, a push or the keyboard, which do. `isHittable` asks first too: XCTest fails the test if it is asked while a page arrives.
**Can go wrong:** a view that ignores taps while standing still looks ready. **Without ios-slim:**
`RunLoop.current.run(until: Date() + 0.3)` after your own fast wait. 0.1 s lost taps.

### A tap ends when it is handled

XCTest holds each tap for ~0.3 s; the finger is down for 50 ms of it. The app says when the finger has lifted and the event is
handled, and the test goes on. Finding the element and waiting for idle stay XCTest's. The next event, and the end of the test, wait
for XCTest's own word. **Can go wrong:** if that word is an error, the test fails at its end with `a tap failed: …`, not on the
tap's line. Taps outside the app take as long as ever; swipes, long presses and typing are left alone. **Without ios-slim:** hard.

### A lost tap is made again

On a busy Mac a tap now and then does nothing: three in a full run on five and six simulators. We found three ways. SwiftUI makes
the button anew under the finger and calls its gesture off; the screen has only just come in and nothing listens yet; or an open
menu's items are made anew. In these the app can tell that no action ran, and says so. The test waits for stillness, checks that the
button is still there, and taps once more. The report names each: people lose those taps too. **How it was tried:** every fourth tap
was called off on purpose; the false alarms were counted in passing runs. Menus came later: one forced case, and 21 ordinary taps
without a false alarm. **Can go wrong:** a test about a button's first tap must not get a second. It starts with
`setenv("IOS_SLIM_ONE_TAP", "1", 1)`. A tap lost in UIKit's own controls goes unnoticed, as before. **Without ios-slim:** hard. Never
repeat a tap [without asking the app](lessons.md#what-didnt-work).

### Waiting for a covered button

XCTest taps a covered button's middle without a word, and what is on top gets the tap. This was behind 2 of 5 failures with four
simulators. XCTest asks twice where the button can be hit; ios-slim lets the second answer wait up to 3 s for it to be clear. It
stays one tap. A button that is covered for good costs 3 s, and the log says so. **Without ios-slim:** wait for `isHittable`.

### A label that comes late

A button in a menu that is opening has its identifier 0.1 to 0.2 s before its label, so a test that finds it by the one reads "" for
the other. ios-slim reads an empty label again while the screen is still changing, for 0.5 s at most, and once only for a button that
really has none. **Without ios-slim:** find the button by its label, or wait for the label.

### Idle without the animations report

Before each action XCTest waits for idle and for the app's animations to report their end. Sometimes that report never comes and the
test hangs for a minute. With UIKit's animations off, idle alone is enough. SwiftUI's are no longer waited for; the check for
stillness covers taps.

### Evidence and costs

The first failure in a test saves the app's last eight taps, the element tree and a picture. `ios-slim test --costs` prints the time
by kind of call, at the price of some work in each. **Without ios-slim:** an `XCTestObservation` of about 20 lines.

### A runner without accessibility

The test runner is an app too, with an empty screen. When XCTest turns accessibility on, iOS loads into the runner all that it takes to
describe a screen nobody will look at. ios-slim makes that one method of `UIApplication` do nothing, in the runner alone. The app under
test keeps its accessibility, which is how XCTest reads the screen. It counts once for each start of `xcodebuild`, so it matters most for
one class or one test. **Without ios-slim:** the same method, replaced in a `+load` of your UI test target, may come too late; we didn't try.

### A swiped list goes to its end

A swiped list coasts for ~2 s and XCTest waits, ~66 s in a full run. UIKit's speed and rate of slowing give the place where it will
stop. ios-slim moves it to one point before that and lets it crawl the rest, so UIKit ends the scroll itself. Sideways and paged
scrolling are left alone. **Can go wrong:** rows on the way are never shown, so a test of what loads during a scroll sees something
else. It needs a private value, and without it lists coast again. **Without ios-slim:** drag, and hold still at the end.

### Fast answers about conformance

SwiftUI keeps asking the Swift runtime whether a type conforms to a protocol. An iPhone has a table of answers. A simulator
hasn't: for each new pair the runtime reads every conformance of ~1,000 libraries, 0.5 to 1.3 ms, 11 to 16% of the app's CPU.
The runtime does ask the system's loader, dyld, first, which in a simulator mostly answers "don't know". ios-slim gives dyld the
missing table (4 MB) and has the runtime ask about your app's own types too, not only iOS's. What the table can't be sure of,
such as a type that is compared by name, goes to the runtime as before.

**Can go wrong:** a wrong answer would change how the app behaves, and this leans on private functions. So the library tries known
answers before it uses the table and stays out if one is off, an iOS without those functions runs as if it weren't there, and
`inject/speed/check.sh` compares it with the runtime over tens of thousands of pairs. ios-slim runs that check once for each new iOS,
~40 s after the first run's report; until it has passed, this part and the next two are off.

### No typing statistics

iOS records how people type, and a simulator never sends it anywhere. Nine methods do nothing instead, each only if its types are
what they were. The measured 187 to 165 s also had the app's `URLCache` kept off the disk (5.6% of its CPU), which ios-slim doesn't
do for you; see [below](#worth-copying-not-in-ios-slim).

### Cheaper looks at the screen

For each value it reads, XCTest's code in the app writes a debug line and only then asks whether anyone listens. A navigation bar
walks all its views each time it is asked for one. Together these were a third of a look. ios-slim skips the text, and keeps the
bar's list until the main thread comes round again. The elements found were the same, by checksum, on two screens.

### A cheap search of libraries

With accessibility on, which UI tests need, iOS searches the names of ~1,000 libraries each time one more loads. That kept a core
busy for seconds after a launch. The same method now looks at each library once per name.

### No build when nothing changed

`xcodebuild test` plans the build again (~14 s), and even `test-without-building` loads the project (~5 s) unless it gets the
`.xctestrun` file. ios-slim compares names, times and sizes of the files git sees. `"prepare"` runs only when files came or went, or
a project definition changed. It looks at the whole repository, because an app in a monorepo uses code beside it.
If git ignores the project folder, ios-slim also checks the files inside it. If that builds too often, leave folders out
with `"ignore": ["*.md", "../../web/*"]`. **Can go wrong:** code in another repository or a submodule isn't seen;
delete `.ios-slim/built.json`.
**Without ios-slim:** `build-for-testing` once, then `test-without-building -xctestrun FILE`.

### One build at a time, outside the lanes

Two compiles at once take longer than one after the other, and starve running tests. The build is for one processor type and without
the editor's index. **Without ios-slim:** `ONLY_ACTIVE_ARCH=YES COMPILER_INDEX_STORE_ENABLE=NO`. Your own builds can stand in the
same line: `ios-slim turn build -- xcodebuild …`.

### A compile cache for all checkouts

Agents work in separate checkouts, and each compiles nearly the same files. Xcode's cache works by content, but compiled files
contain their own path. So paths are written as `/^src` and `/^dd`, and two checkouts produce the same thing, with a third of the
CPU. **Can go wrong:** other tools see those paths too. It is off unless you set `"compileCache": true`, and in a folder whose name
has a space.

### Starting over instead of launching

`launch()` costs about 6 s, 3 to 4 of them XCTest's own session, which even an empty app pays. If the app says that it can start
over, a test's first `launch()` hands it the new arguments and environment. ios-slim closes sheets and the keyboard, your code resets
what the app remembers, and the test goes on. In the source project that took 1 s, later 0.44 s, mostly by work on the app. It is a
real launch when the test launches again or calls `terminate()` first, when something on the screen won't close in 5 s, and when the
app doesn't answer in 8 s, or in 17 s after saying it heard. **Can go wrong:** what your reset forgets leaks into the next test.
`--without session` tells. [Fast tests](fast-tests.md) has the steps. **Without ios-slim:** one launched app in a static variable, a
file with the arguments, and a Darwin notification.

### Animations off

After every tap XCTest waits for what slides and fades: 42% of the demo's time when it starts over. `"animations": "off"` calls
`UIView.setAnimationsEnabled(false)`. SwiftUI's own aren't covered, and a test about an animation fails, so it is your choice.
`--costs` shows yours as `idle`. **Without ios-slim:** that line behind a launch argument.

### Work on the Mac, asked for by a test

A UI test can't run a program on the Mac, and an `xcodebuild` for each class that needs its own data cost ~20 s. The test writes a
file, and ios-slim runs your `"request"` command and hands back what it printed. **Can go wrong:** a command that fails fails the
run, even if the test ignores it. One that takes over 30 s looks like a stall. **Without ios-slim:** a simulator sees the Mac's
`/tmp`, so a file and a small loop will do.

### A backend for each lane, kept warm

Two simulators on one database break each other's tests. `lane.up` starts yours while the simulator boots, and `lane.down` waits
until the lane has been idle, so the next run finds it there. The gain was that project's script; ios-slim gives it a place. As data
grew its 6 s became 12 to 23, then 3 when only changed tables were copied. A kept database [keeps its
faults](lessons.md#what-didnt-work).

### Worth copying, not in ios-slim

- **`AG_ASYNC_LAYOUTS=0`** in `app.launchEnvironment`, undocumented, stops SwiftUI from working out all its types' layouts at launch:
  4.73 to 3.99 s of CPU a launch, one measurement. Nothing was left to see in a full run once the app no longer launched for each test.
- **Keep `URLCache` off the disk in tests:**
  `URLCache.shared = URLCache(memoryCapacity: URLCache.shared.memoryCapacity, diskCapacity: 0)`.
- **Don't look for system alerts before each touch.** XCTest does, 55 ms each, 66 s in a full run. None of 160 runs had met one. The
  private key `doesNotHandleUIInterruptions` on `XCUIApplication` skips it. If an alert does come, the tap fails.
- **End "it must not appear" early.** The source app could say that no request, delay or animation was pending: 17 checks took 25 s
  of a possible 52.

## Decisions that look odd

- **A command, not a server.** Waiting callers look three times a second, ~1 ms each. A server must be installed, started and upgraded, and
  when it dies everybody stops. Without one, a crash loses nothing.
- **Not an MCP server.** Its tool descriptions would sit in every session's context to do what one command does, and CI and people
  couldn't use it. A skill alone isn't enough either: advice doesn't lock a simulator. So there is a skill on top of the command.
- **Injected, not linked.** A package would mean a change in every project before the first second is saved. The price is private
  API.
- **Python 3.9 and nothing else.** It comes with Xcode. A call costs ~50 ms. Swift would need a binary for each release.
- **Least lane time first, not first come.** Otherwise the agent that starts the most runs gets the most simulators.
- **Apple's simulator and Apple's `xcodebuild`.** A pass has to mean what it means in Xcode.
- **A new simulator boots twice.** Slim from the start 7 of 15 launches hung, with a full first boot 0 of 20. It is ready no later.
- **A stalled test that passes the second time counts as passed.** A plain failure is never retried.
- **Not for** real devices, many Macs, or what only an iPhone shows (performance, push delivery). A slow app stays slow.

## Undecided

- **A lane without a simulator**, which falls back to a real one. Needs a measured comparison first.
- **UI tests written with Swift Testing**, new in Xcode 27.3, on more than one simulator.
- **Only the tests a change can affect.** The source project matches accessibility identifiers in changed files. Not general yet.
- **What each part gains alone** against plain XCTest, on another app or another Mac. [Not measured](evidence.md).
