# How ios-slim works

For whoever changes ios-slim, and for a skeptic who wants to know what it does to a test run. To use it, read the [README](../README.md).

[The queue](#the-queue) · [What keeps the Mac alive](#what-keeps-the-mac-alive) · [The test run](#the-test-run) · [Contracts](#contracts) · [Why a run
can be believed](#why-a-run-can-be-believed) · [Every technique](#every-technique), what can go wrong with it and how to have it without ios-slim ·
[Decisions that look odd](#decisions-that-look-odd)

UI tests on a simulator are slow for three reasons:

1. **Too few simulators at once.** Each takes gigabytes. Two agents that both start tests don't know about each other, and the Mac swaps or stops
   answering. ios-slim has one queue for everybody, and opens simulators while the Mac has room.
2. **The simulator does work nobody asked for:** news, Siri, widgets, statistics. ios-slim turns that off before it boots.
3. **The tests mostly wait.** Many launch the app in every test (~6 s), XCTest's wait looks once a second, and every tap has a pause. ios-slim loads a
   library into the app and one into the test runner, which replace the waiting with signals.

**Words.** A *lane* is one simulator, its number, and what your project starts for it, such as a backend. A *turn* is a named lock that one command on
the Mac has at a time, such as `build`. A *job* is one caller that wants lanes, and a *session* is whose job it is. A *stock run* is
`ios-slim test --without all`.

```
ios-slim test ──▶ runner ──▶ queue ──▶ machine          ios-slim run -- COMMAND ──▶ queue
                   │ for each lane
                   ▼
                 slim simulator, your lane.up, xcodebuild ─┬─ your app      + inject/app, inject/speed
                                                           └─ test runner   + inject/runner
```

[AGENTS.md](../AGENTS.md) says what each file is for.

## The queue

There is no server. The state is one JSON file behind a lock. Every command takes the lock, removes callers that are gone, decides who is next, saves,
and lets go. A job *is* its process (pid and start time), so a killed agent needs no cleanup. Its `xcodebuild` is stopped within 3 s, and its lanes
are lent again after 5. A run that is stopped while a simulator boots leaves it to the same 5 s, and whoever gets it next waits for that boot.

The rules, in order:

1. A job with no lane comes before one that wants another.
2. Then the session that has used the least lane time lately. That time halves every hour. Ten runs of one agent count as one agent. A session is
   `IOS_SLIM_SESSION`, or the id that Claude Code or Codex sets, or else the folder.
3. When a job has no lane and none is free, a job of the session that holds the most gives one back **at the end of a test class**, never its last.
   With `"share": "tests"` it is at the end of a test. Nothing is killed for fairness.
4. A new lane opens only while the Mac has room. One look at the Mac says how many more fit, and they open together. At most two simulators boot at
   the same time, because [booting is the heavy part](evidence.md#opening-several-simulators). If no lane is in use and the Mac is only busy, not in
   trouble, one opens after two minutes all the same.
5. Of the free lanes a job gets the one its project used last: the backend there is probably still right.

A simulator belongs to the queue by its name, `ios-slim 1`, `ios-slim 2` and so on. One that you gave such a name yourself is used and deleted like
the rest. Half an hour after the last job, a `sleep` that was left behind shuts them down (`"off"`). It never touches one that somebody has, or one
you named in `"devices"`.

## What keeps the Mac alive

- **Room for one more** means 8% of the CPU idle and 20% of memory free (`"idle"`, `"free"`), and none of the trouble below. Each further one at the
  same look needs its share of the idle CPU (a quarter if there can be four) and 2 GB.
- **At most** one lane for every two fast cores or 6 GB, whichever is less (`"lanes"`).
- **Below 15% free memory** only one is lent, and runs with several give them back one by one.
- **A guard beside each `ios-slim test`** reads the Mac every 5 s. After three bad readings in a row (critical memory pressure, under 10% free, a
  screen that takes 2 s to answer) it stops one run, and the others go on if that was enough. `ios-slim run` has no guard.
- **A frozen process stops every run.** Four hangs of one Mac were a macOS bug, not load: a process stuck half way through starting. Whatever asks
  about it sticks too, and the Mac panics 6 to 30 minutes later with its CPU mostly idle. So the guard asks about every process from a child of its
  own. No answer in 20 s is the sign. Only a restart helps, and the warning leaves time to save.

This makes a hang less likely, not impossible. [The load average decides nothing](lessons.md#signals-that-mislead).

## The test run

**Build** (`ios_slim/build.py`). If no file in the git repository, no build setting and no Xcode version changed, it goes straight to the tests.
Otherwise it takes the `build` turn. Lanes are asked for after the build, so a build never holds a simulator. A checkout has one run at a time: a
second build would replace the app under test.

**Share** (`ios_slim/runner.py`). Each lane gets the whole list of classes and takes the next one when it is free. A run asks for one lane per 45 s of
tests, because starting one costs about 15 s, or per 25 s when tests are shared. The first run of a suite, whose length nobody knows, asks for all.
Unit tests go to the first lane.

**Stall** (`ios_slim/lane.py`, `ios_slim/xclog.py`). It reads the log as it grows. A stall is 20 s of silence while XCTest waits for the app to be
idle, or 30 s inside a UI test (`"silence"`; the first limit is two thirds of it). A unit test may be silent for its `"allowance"` (180 s) and 30 s
more. ios-slim takes a picture and tries the test once more, and the report names it. There is no second try if the test had already failed, with
`--repeat`, for Swift Testing, or in a test plan with several configurations.

**Verdict** (`ios_slim/report.py`). It comes from each test's own line, [never from the last summary](lessons.md#signals-that-mislead). The run fails
if

- a test failed, crashed, started and never ended, or stalled and was skipped the second time;
- the test runner crashed before a test had started;
- of a target that was to run, nothing ran and nothing ended. One without any tests is fine if the log shows its end;
- a class ran only partly or not at all. The library in the runner first says every class and its number of tests, and these are counted off. A stock
  run has no library, so it lacks this check;
- a test ran fewer times than `--repeat` and the test plan's configurations ask for. If it was skipped in one of its rounds, one round in each
  configuration is enough: Swift Testing doesn't repeat a skip;
- a test you named didn't run, no test ran, or all were skipped. Xcode says nothing about a misspelled Swift Testing name, and the log has only the
  test's short name, which two tests can share. The full ones come from Xcode's result bundle. If they are needed and it can't be read, that fails
  the run too;
- `xcodebuild` says it failed though no test did, or a `"request"` command failed or wasn't done 10 s after the tests;
- the runner crashed three times, three lanes didn't come up, or `"timeout"` was reached.

Skipped tests don't fail a run unless all were skipped. The summary counts those of which no round passed.

**`xcodebuild` doesn't have the last word.** Normally ios-slim stops it 3 s after every target has ended and output has stopped, saving 15 to 30 s of
putting its results together. By then each test's own end has been read, so what is given up is only an error of `xcodebuild`'s about itself. A
`TEST EXECUTE FAILED` that did arrive fails the run, also one printed while it is being stopped.

**Trials.** `--failed` runs what failed or was still running when a run stopped. Changing the project's `--without` or `--animations` makes a trial:
it changes nothing in that list. A skipped test leaves the list. With `--repeat` or several configurations, a pass needs enough rounds.

## Contracts

Other code may rely on these. Everything else can change, `ios-slim --json` too.

**The last line** of `ios-slim test` on stdout, with nothing after it. Match how it begins:

| Line | Exit code |
|---|---|
| `RESULT: passed` | 0 |
| `RESULT: built (no test was run)`, after `--build` | 0 |
| `RESULT: failed`, or `RESULT: failed (build, N s). All of it: PATH` | 1 |
| `RESULT: not run (REASON)` | 2 |
| `RESULT: not finished (stopped by a signal)`. If the guard did it: `(stopped by a signal; the reason is above)` | 143 or 130 |

**The run's folder**, `.ios-slim/runs/<run>/`, has a `lane-N.log` for each lane, by the lane's number in the queue. `result.json` and `junit.xml` are
written when the tests are over, so a run that was stopped has none. `failures/` is there if something failed or stalled.

**`ios-slim run -- COMMAND`** gives the command `$SIM_UDID` and `$IOS_SLIM_LANE`, and returns its exit code.

**`lane.up`** in `.ios-slim.json` is any command. It gets the same two variables, and may append `NAME=value` lines to the file `$IOS_SLIM_ENV`: they
reach the app and the tests on that lane. It has 10 minutes. `lane.down` runs when this project hasn't used the lane for `lane.idle` seconds.

**A test plan with several configurations** has to run each test once in each, times `--repeat`. A configuration that is off isn't counted, nor is
one for the tests that it leaves out by name (`SkipTestIdentifiers`, `OnlyTestIdentifiers` in the `.xctestrun` file). Not seen: a test that is
missing in a configuration that picks tests by their tags; one that is missing in all of them, unless its class says how many tests it has, and
that count is for all configurations together; an argument of a Swift Testing test that is missing in one. Such a run gives no simulator back between
two classes: the class it left would miss a configuration.

Inside ios-slim:

- **The class list** is a folder. `order` has `Target/Class` lines, longest first by last time's durations. A runner takes a class by creating
  `taken/Target.Class`; the kernel lets one win (`O_EXCL`). If tests are shared, each has a file there too, and `tests/` says which a class has. A
  file `yield-N` asks for a lane back, and the runner that removes it is the one that goes.
- **The app and the test runner** talk through files in `/tmp/ios-slim-<uid>/<simulator id>/`, which both see because a simulator shares the Mac's
  file system. The count of the app's layouts is memory that both have.
- **The test runner tells `xclog.py`** things in lines that begin with `ios-slim: `, such as `ios-slim: class AppUITests/Login 4`, or with `costs: `.

## Why a run can be believed

The tests are yours, unchanged, on Apple's simulator, run by Apple's `xcodebuild`.

- **The libraries exist only in that run.** The run's copy of the `.xctestrun` file names them. Your project has no package, import or build setting
  of ours, a release build can't contain them, and nothing on the Mac is patched. Real devices are never involved.
- **They replace private methods, and check first.** Each must exist and have the types it was written for (`inject/Shared.swift`, `method`). If not,
  that part stays out, the end of the run [names it](troubleshooting.md#a-new-xcode-or-ios), and the tests run at Apple's speed there.
- **That doesn't catch a method that looks the same and does something else.** For that there are audits. `IOS_SLIM_CHANGES=audit ios-slim test`
  compares the layout signal with looking every 0.1 s. `inject/speed/check.sh` compares the speed library, which stands in for two functions of the
  Swift runtime and two of the system's loader, with that runtime. ios-slim runs the second by itself, once for each build of the libraries and iOS.
- **What it repairs, it reports:** a stalled test that passed the second time, and the first ten lost taps. The lane logs have them all.
- **One run answers "is it ios-slim?"** `--without all` loads no library, changes nothing in the `.xctestrun` file but what your `lane.up` passes on,
  and uses one lane.

**A stock run is not quite plain Xcode.** The simulator is still slim (`--without all,slim` changes that too). Stalls are watched for, a test has a
time limit (`"allowance"`), and the build is for one processor type and skipped if nothing changed. For the last word, run `xcodebuild test` on a
simulator of your own.

## Every technique

"Suite" is a private app's 250 to 300 tests, measured with older scripts. "Demo" is `examples/Demo`, timed with this repo's code. Most gains are from
one run each way, where a few percent is noise: [Gain by part](evidence.md#gain-by-part) says how each was measured. The last column is what follows
`--without`, unless it says otherwise.

| Technique | Gain | Where | Off with |
|---|---|---|---|
| **The simulator** | | | |
| [Services off before the boot](#services-off-before-the-boot) | 208 processes, 9.0 GB to 113, 3.8 GB, on a macOS with a memory bug | `ios_slim/slim.py` | `slim` |
| [The log service off](#the-log-service-off) | 2.2 of 10.9 s of service CPU a minute | `ios_slim/slim.py` | `slim` |
| [Services that restart for ever](#services-that-restart-for-ever) | 0.15 core a simulator | `ios_slim/slim.py` | `slim` |
| [Stopping what comes back](#stopping-what-comes-back) | ~30 s a simulator and run | `ios_slim/slim.py` | `slim` |
| **The run** | | | |
| [As many simulators as fit](#as-many-simulators-as-fit) | Suite 638 to 398 s, with three other changes | `ios_slim/core.py`, `queue.py`, `machine.py` | `--lanes 1` |
| [One list of classes](#one-list-of-classes) | Lanes end 11 s apart, was up to 60 s | `inject/runner/Suites.swift` | `--lanes 1` |
| [Help with the last classes](#help-with-the-last-classes) | Two classes 114 to 81 s | `inject/runner/Suites.swift` | off unless `--share tests` |
| [No log stream, no film](#no-log-stream-no-film) | 155 to 135 s | `ios_slim/xctestrun.py` | `all` |
| [Starting and ending at once](#starting-and-ending-at-once) | ~15 s at the start, 15 to 30 s at the end | `ios_slim/slim.py`, `lane.py` | – |
| [Stalls end early](#stalls-end-early) | A stall costs ~20 s, was up to 180 s | `ios_slim/xclog.py` | – |
| [Watching without small programs](#watching-without-small-programs) | ~160 process starts a second to none | `ios_slim/lane.py`, `queue.py` | – |
| [Nothing for Spotlight](#nothing-for-spotlight) | Not measured | `ios_slim/runner.py` | – |
| **The test process** | | | |
| [Waits that look when the screen changes](#waits-that-look-when-the-screen-changes) | 187 to 177 s, against a look every 0.1 s | `inject/runner/Waits.swift`, `ChangeWatch.swift`, `inject/app/Changes.swift` | `waits` |
| [`exists` stops at the first match](#exists-stops-at-the-first-match) | 44 to 14 ms a check | `inject/runner/Waits.swift` | `waits` |
| [Tap when the button is still](#tap-when-the-button-is-still) | Pauses 221 to 94 s a suite | `inject/app/Stillness.swift`, `inject/runner/Taps.swift` | `taps` |
| [A tap ends when it is handled](#a-tap-ends-when-it-is-handled) | With the one above, suite 721 to 632 s | `inject/app/Touches.swift`, `inject/runner/Taps.swift` | `taps` |
| [A lost tap is made again](#a-lost-tap-is-made-again) | 30 of 30 repaired, 0 false alarms in 1,260 | `inject/app/Lost.swift`, `inject/runner/Taps.swift` | `taps` |
| [Waiting for a covered button](#waiting-for-a-covered-button) | Fewer false failures, not counted | `inject/runner/Taps.swift` | `taps` |
| [A label that comes late](#a-label-that-comes-late) | One false failure less | `inject/runner/Labels.swift` | `taps` |
| [Crashes on other simulators don't count](#crashes-on-other-simulators-dont-count) | One crash no longer fails every lane | `inject/runner/Crashes.swift` | `speed` |
| [Idle without the animations report](#idle-without-the-animations-report) | Avoids a hang of a minute | `inject/runner/Waits.swift` | `waits`; on only with animations off |
| [Evidence and costs](#evidence-and-costs) | A rerun saved for each failure | `inject/runner/Suites.swift`, `Costs.swift` | `all` |
| [A runner without accessibility](#a-runner-without-accessibility) | 5.0 to 2.5 s to the first test | `inject/runner/Start.swift` | `speed` |
| **The app process** | | | |
| [A swiped list goes to its end](#a-swiped-list-goes-to-its-end) | Suite 585 to 532 s; 30 to 44 s is fairer | `inject/app/Touches.swift` | `scroll` |
| [Fast answers about conformance](#fast-answers-about-conformance) | With the next one, 187 to 165 s | `inject/speed/conformances.c` | `speed` |
| [No typing statistics](#no-typing-statistics) | Was 7.5 to 9.9% of the app's CPU | `inject/speed/quiet.m` | `speed` |
| [Cheaper looks at the screen](#cheaper-looks-at-the-screen) | 35 to 24.5 ms a look | `inject/speed/looks.m` | `speed` |
| [A cheap search of libraries](#a-cheap-search-of-libraries) | 0.76 to 0.002 ms a repeated search | `inject/app/Libraries.swift` | `speed` |
| **The build** | | | |
| [No build when nothing changed](#no-build-when-nothing-changed) | ~14 s and ~5 s a run | `ios_slim/build.py` | – |
| [One build at a time, outside the lanes](#one-build-at-a-time-outside-the-lanes) | Not measured | `ios_slim/build.py`, `queue.py` | – |
| [A compile cache for all checkouts](#a-compile-cache-for-all-checkouts) | A new checkout's first build 124 to 58 s | `ios_slim/build.py` | off unless `"compileCache"` |
| **The project's side** | | | |
| [Starting over instead of launching](#starting-over-instead-of-launching) | Demo 90 to 24 s | `kit/SlimReset.swift`, both `Session.swift` | `session` |
| [Animations off](#animations-off) | Demo 105 to 90 s; 42 to 26 s when it starts over | `inject/app/Animations.swift` | off unless `--animations off` |
| [Work on the Mac, asked for by a test](#work-on-the-mac-asked-for-by-a-test) | ~20 s a class to ~0.3 s | `kit/SlimHost.swift`, `ios_slim/backend.py` | leave out `"request"` |
| [A backend for each lane, kept warm](#a-backend-for-each-lane-kept-warm) | 33 to 40 s a run to 6 s | `ios_slim/backend.py` | leave out `"lane"` |

**`taps` leaves out the fast waits too.** They return as soon as an element is there, when it may still be sliding into place. Without the part that
then lets the button settle, the next tap is lost.

### Services off before the boot

A simulator runs most of what an iPhone runs. Its `launchd` reads which services are off from a file, `disabled.plist` under `/private/var/tmp`, so
ios-slim writes that before the boot. `launchctl` afterwards would cost some 80 calls and a restart. The idea and part of the list are
[simslim](https://github.com/MobAI-App/simslim)'s. The list has 90 services, fewer if an app needs some: `ios-slim test` reads which frameworks the
app links and leaves on what they need, for all projects that share the simulators. The very first boot [has to have everything
on](lessons.md#what-didnt-work). `simctl erase` keeps the file and `simctl clone` loses it.

**Can go wrong:** an app reaches a service without linking its framework. `"keep"` leaves groups on, and `ios-slim slim --list` names them. If iOS
changes the file's format, ios-slim won't touch it, and no simulator comes up. **Without ios-slim:** simslim.

### The log service off

`diagnosticd` passes every log line in the simulator to the Mac's own, for nobody. With it off, the Mac's `diagnosticd` fell from 0.15 core to nearly
none. **Can go wrong:** `log stream` shows nothing (`log show` works). `"keep": ["logging"]` brings it back. Each log line now asks `launchd` for the
missing service, 2 to 3% of a core during tests. **Without ios-slim:** `xcrun simctl spawn UDID launchctl bootout system/com.apple.diagnosticd`, after
each boot.

### Services that restart for ever

Some services find nothing to do in a simulator, quit, and are started again every 10 s. Another iOS will have others. To find them, list the
simulator's processes ten times a second for a minute, and count the new ones.

### Stopping what comes back

iOS turns some services on again while it is used, and a few aren't governed by the file. ios-slim asks `launchd` what is *running* and stops those
with `launchctl bootout`. Restarting the simulator for them had cost every run 30 s.

### As many simulators as fit

A UI test mostly waits, so one simulator leaves most of a Mac idle: [71 tests](evidence.md#more-simulators) took 549 s on one and 185 s on four. The
gain ends somewhere: on eight fast cores [a fifth and a sixth](evidence.md#four-five-or-six-simulators) saved 7% together, each test took 22% longer,
and tests began to fail. **Can go wrong:** tests that are only just fast enough fail, and tests that share a database break each other. **Without
ios-slim:** `xcodebuild test -parallel-testing-enabled YES`, for one run.

### One list of classes

Dividing classes beforehand needs their durations, which change with the load, so one simulator sat idle at the end. Now each runner is given every
class and takes the next. Old durations only decide the order, longest first. **Can go wrong:** which classes share a simulator changes from run to
run, so a test that leans on another class fails one day. UI tests written with Swift Testing can't be shared out; a run that has some stays on one
simulator. **Without ios-slim:** Xcode's parallel testing shares classes the same way.

### Help with the last classes

A class belongs to one lane, so a run of two classes uses two, however many are free. With `"share": "tests"` a lane with no class left helps with one
that is still going, from its last test, while its owner comes from the front. With `--repeat` or several configurations of a target, classes stay
whole. **It is off by default** because it changes the order inside a class. `ios-slim test --backwards` finds the tests that mind.
`class func setUp()` runs once more in each lane that helps.

### No log stream, no film

During a UI test Xcode streams the app's system log to itself, 60% of a core, and films the screen. ios-slim sets `OS_ACTIVITY_MODE=disable` and asks
for screenshots instead. **Can go wrong:** `os_log` and `Logger` lines are missing from the output; `print` works. To have them, let `lane.up` write
`OS_ACTIVITY_MODE=default` to `$IOS_SLIM_ENV`. **Without ios-slim:** the same edit in the `.xctestrun` file that `build-for-testing` makes.

### Starting and ending at once

`xcodebuild` shuts down a simulator that it booted itself, so ios-slim boots it and leaves it on. After the last summary it stops `xcodebuild` after 3
s of silence, or 60 s if it needs the result bundle to check a Swift Testing name. With `--repeat` it waits for Xcode's own last line.
It turns off Xcode's diagnosis after a failure on Xcode 16 and up, except with `--without all`.
**Can go wrong:** simulators keep their memory for half an hour; `ios-slim off` ends that. **Without ios-slim:** `xcrun simctl bootstatus UDID -b`,
and `-collect-test-diagnostics never`.

### Stalls end early

If the app never becomes idle, each tap waits 60 s until the test's limit ends it. The slowest of 2,489 healthy waits for idle took 1.8 s, so 20 s is
safe. A runner that crashes in every test is started again each time, ~18 s apiece: 27 times in 9 minutes, once. So three crashes end it. **Can go
wrong:** a UI test that is silent for 30 s on purpose; raise `"silence"`. **Without ios-slim:**
`-test-timeouts-enabled YES -default-test-execution-time-allowance 60` limits the damage.

### Watching without small programs

The first runner was a shell script. Its loops and its queue started ~160 processes a second with four simulators, enough for the queue to find the
Mac too busy for another one. Now one process reads the logs and sleeps in the kernel (`kqueue`), and whether a process lives is one kernel call.
**Can go wrong:** that call's structure is read by position. If the kernel gives less than expected, the caller counts as alive.

### Nothing for Spotlight

Spotlight reads every file that grows, and a test log grows every 0.3 s. It leaves out folders whose name begins with a dot, so everything is in
`.ios-slim`. `.noindex` worked in one place of two, `.metadata_never_index` in none. **Without ios-slim:** `-derivedDataPath .build/…`.

### Waits that look when the screen changes

`waitForExistence` looks about once a second, so it costs a second even for what is already there. Looking more often costs the app 30 to 50 ms a
look, mostly to find what the last look found. So the app counts its layouts in memory both processes have. After a look that found nothing the test
waits for that number to change, at least 0.05 s and at most 0.3 s. With the speed library, looks fell from 490 to 409. **Can go wrong:** something
appears without a layout, as a system pop-up does. The look at 0.3 s finds it. **Without ios-slim:** a helper that checks `exists` every 0.1 s gets
most of it. Then let the screen settle before the next tap.

### `exists` stops at the first match

`app.buttons["save"].exists` walks the whole screen in case a second one matches. For "is there any", `.firstMatch.exists` gives the same answer.
Something absent still costs a full walk. A tap on a query with two matches still fails. **Without ios-slim:** write `.firstMatch.exists` yourself.

### Tap when the button is still

A tap on a button that is still sliding is lost. XCTest's slow waits hide this. A fixed pause of 0.3 s works, and is nearly always too long. So the
test asks the app about the point that XCTest is about to tap, after any scroll. The app answers when what is drawn there has been the same for three
frames, ~50 ms. A spinner in another corner no longer holds a tap up. But if anything on the screen has moved since the test
began to look for the button, XCTest first looks where it is now.

The test waits 0.3 s at most, or 1.5 s for a sheet, a push, the keyboard, or a list that coasts under the finger. Where the app and XCTest may count
from different corners, in landscape or in a part of an iPad's screen, the whole screen has to be still. So it does for `isHittable`: XCTest fails the
test if it is asked while a page arrives. **Can go wrong:** a view that ignores taps while standing still can look ready.
**Without ios-slim:** `RunLoop.current.run(until: Date() + 0.3)` after your own fast wait.

### A tap ends when it is handled

XCTest holds each tap for ~0.3 s; the finger is down for 50 ms of it. The app says when the finger has lifted and the event is handled, and the test
goes on. Finding the element and waiting for idle stay XCTest's. The next event, and the end of the test, wait for XCTest's own word. **Can go
wrong:** if that word is an error, the test fails at its end with `a tap failed: …`, not on the tap's line. Taps outside the app take as long as ever;
swipes, long presses and typing are left alone. **Without ios-slim:** hard.

### A lost tap is made again

On a busy Mac a tap now and then does nothing: three in a full run on five and six simulators. We found three ways. SwiftUI makes the button anew
under the finger and calls its gesture off; the screen has only just come in and nothing listens yet; or an open menu's items are made anew. In these
the app says that no action ran. The test checks that the button is still there and repeats the tap with the same wait. The report
names each, because people lose those taps too. To test it, every fourth tap was called off on purpose. For menus there is only one forced case, and
21 ordinary taps without a false alarm.

**Can go wrong:** a test about a button's first tap must not get a second. It starts with `setenv("IOS_SLIM_ONE_TAP", "1", 1)`. This also skips the
wait for a disabled button to become enabled. Use it too for a menu that stays open after its item has run (`.keepsMenuPresented`) and makes its
items anew. A tap lost in UIKit's own controls goes unnoticed, as before. **Without ios-slim:** hard. Never repeat a tap
[without asking the app](lessons.md#what-didnt-work).

### Waiting for a covered button

XCTest taps a covered button's middle without a word, and what is on top gets the tap. This was behind 2 of 5 failures with four simulators. XCTest
asks twice where the button can be hit; ios-slim lets the second answer wait up to 3 s for it to be clear. It stays one tap. A button that is covered
for good costs 3 s, and the log says so.

XCTest's slow waits also hide a button that is enabled a moment after it appears. If the button is disabled, ios-slim waits up to 1 s for that, and
the log says so. Then it taps. Before, one that needed 0.4 s lost its tap in 5 of 5 runs of the demo, and since in none of 7. **Without ios-slim:**
wait for `isHittable` and `isEnabled`.

### A label that comes late

A button in a menu that is opening has its identifier 0.1 to 0.2 s before its label, so a test that finds it by the one reads "" for the other.
ios-slim reads an empty label again while the screen is still changing, for 0.5 s at most, and once only for a button that really has none. **Without
ios-slim:** find the button by its label, or wait for the label.

### Crashes on other simulators don't count

When an app crashes, Xcode tells every test runner on the Mac, by the name of the process alone. The test that is running then fails on *each*
simulator with an app of that name: other lanes, another agent's run, a second checkout. It says `Critical process Demo crashed in (null)`, and its
own app is fine. The message has the process id and not the simulator, and the crash report comes seconds too late. But every process on a simulator
is started by that simulator's own `launchd_sim`, the test runner too. So the runner looks four times a second who started each new process, at 0.35
ms a look, and ignores a crash of one with another parent than its own. An app that crashed before the runner saw it counts as the test's own.
[Measured](evidence.md#crashes-on-other-simulators). **Without ios-slim:** run a test again alone if it failed with that message.

### Idle without the animations report

Before each action XCTest waits for idle and for the app's animations to report their end. Sometimes that report never comes and the test hangs for a
minute. With UIKit's animations off, idle alone is enough. SwiftUI's are no longer waited for; the check for stillness covers taps.

### Evidence and costs

The first failure in a UI test saves the app's last eight taps, the element tree and a picture. `ios-slim test --costs` prints the time by kind of
call, at the price of some work in each. **Without ios-slim:** an `XCTestObservation` of about 20 lines.

### A runner without accessibility

The test runner is an app too, with an empty screen. When XCTest turns accessibility on, iOS loads into the runner all that it takes to describe a
screen nobody will look at. ios-slim makes that one method of `UIApplication` do nothing, in the runner alone. The app under test keeps its
accessibility, which is how XCTest reads the screen. It counts once for each start of `xcodebuild`, so it matters most for one class or one test.

### A swiped list goes to its end

A swiped list coasts for ~2 s and XCTest waits, ~66 s in a full run. UIKit's speed and rate of slowing give the place where it will stop. ios-slim
moves it to one point before that and lets it crawl the rest, so UIKit ends the scroll itself. Sideways and paged scrolling are left alone. **Can go
wrong:** rows on the way are never shown, so a test of what loads during a scroll sees something else. **Without ios-slim:** drag, and hold still at
the end.

### Fast answers about conformance

SwiftUI keeps asking the Swift runtime whether a type conforms to a protocol. An iPhone has a table of answers. A simulator hasn't: for each new pair
the runtime reads every conformance of ~1,000 libraries, 0.5 to 1.3 ms. The runtime does ask the system's loader, dyld, first, which in a simulator
mostly answers "don't know". ios-slim gives dyld the missing table (4 MB) and has the runtime ask about your app's own types too. What the table can't
be sure of, such as a type that is compared by name, goes to the runtime as before.

**Can go wrong:** a wrong answer would change how the app behaves, and this leans on private functions. So the library tries known answers before it
uses the table and stays out if one is off, and on an iOS without those functions it runs as if it weren't there. `inject/speed/check.sh` compares it
with the runtime, [millions of pairs](evidence.md#checks-that-count) in about 40 s. ios-slim runs that check with each new iOS, after the first run's
report. Until it has passed, this part and the next two are off. **Without ios-slim:** hard.

### No typing statistics

iOS records how people type, and a simulator never sends it anywhere. Nine methods do nothing instead, each only if its types are what they were.

### Cheaper looks at the screen

For each value it reads, XCTest's code in the app writes a debug line and only then asks whether anyone listens. A navigation bar walks all its views
each time it is asked for one. ios-slim skips the text, and keeps the bar's list until the main thread comes round again. The elements found were the
same, by checksum, on two screens.

### A cheap search of libraries

With accessibility on, which UI tests need, iOS 27 searches the names of ~1,000 libraries each time one more loads. That kept a core busy for seconds
after a launch. The same method now looks at each library once per name. iOS 26.5 has no such search, so there this part is left out.

### No build when nothing changed

`xcodebuild test` plans the build again (~14 s), and even `test-without-building` loads the project (~5 s) unless it gets the `.xctestrun` file.
ios-slim compares names, sizes and times, also the time that `cp -p` can't bring back, of the files git sees, in the whole repository, because an app
in a monorepo uses code beside it. What git doesn't show counts too: the files in submodules, linked folders and the project's local Swift packages,
an `.xcconfig` file given to `xcodebuild`, and ignored code, plists, test plans and `.xcconfig` files, but not other checkouts inside yours.
`"prepare"` runs only when files came or went, or
a project definition changed: the usual files of XcodeGen, Tuist and CocoaPods, any file whose name is in the command, and YAML and JSON files whose
name is anywhere in those, as with `include`. Is yours called by a script or a Makefile? Name it in the command: `make project # app.yaml`. **Can go
wrong:** [it builds too often, or misses a change](troubleshooting.md#it-tests-old-code-or-builds-every-time). **Without ios-slim:**
`build-for-testing` once, then `test-without-building -xctestrun FILE`.

### One build at a time, outside the lanes

Two compiles at once take longer than one after the other, and starve running tests. The build is for one processor type and without the editor's
index. **Without ios-slim:** `ARCHS=arm64 COMPILER_INDEX_STORE_ENABLE=NO`. Your own builds can stand in the same line:
`ios-slim turn build -- xcodebuild …`.

### A compile cache for all checkouts

Agents work in separate checkouts, and each compiles nearly the same files. Xcode's cache works by content, but compiled files contain their own path.
So paths are written as `/^src` and `/^dd`, and two checkouts produce the same thing. **Can go wrong:** other tools see those paths too. It is off
unless you set `"compileCache": true`, and in a folder whose name has a space.

### Starting over instead of launching

`launch()` costs about 6 s, 3 to 4 of them XCTest's own session. If the app says that it can start over, a test's first `launch()` hands it the new
arguments and environment. ios-slim closes sheets and the keyboard, your code resets what the app remembers, and the test goes on. It is a real launch
when the test launches again or calls `terminate()` first, when something on the screen won't close in 5 s, and when the app hasn't said in 8 s that
it heard, or isn't done after 17. **Can go wrong:** what your reset forgets leaks into the next test, and so does work still running in the
background. **Without ios-slim:** one launched app in a static variable, a file with the arguments, and a Darwin notification. [How to add
it](fast-tests.md#start-over-instead-of-launching-the-app).

### Animations off

After every tap XCTest waits for what slides and fades: 42% of the demo's time when it starts over. `"animations": "off"` calls
`UIView.setAnimationsEnabled(false)`, except around a drag of a slider: on iOS 27 it reports the end of the drag only after an animation. **Can go
wrong:** a test about an animation fails, so it is your choice. SwiftUI's own animations [need a line
in the app](fast-tests.md#turn-animations-off). **Without ios-slim:** that call behind a launch argument.

### Work on the Mac, asked for by a test

A UI test can't run a program on the Mac, and an `xcodebuild` for each class that needs its own data cost ~20 s. The test writes a file, and ios-slim
runs your `"request"` command and hands back what it printed. **Can go wrong:** a command that fails fails the run, even if the test ignores it. One
that takes over 30 s looks like a stall. The simulator isn't given back while one is going or waiting, for 10 s at most; then it is ended. **Without
ios-slim:** a simulator sees the Mac's `/tmp`, so a file and a small loop will do.

### A backend for each lane, kept warm

`lane.up` starts yours while the simulator boots, and `lane.down` waits until the lane has been idle, so the next run finds it there. The gain was
that project's script; ios-slim gives it a place. As data grew its 6 s became 12 to 23, then 3 when only changed tables were copied. **Can go wrong:**
a kept database [keeps its faults](lessons.md#what-didnt-work). [How to set it up](fast-tests.md#test-data-and-a-backend-for-each-simulator).

### Worth copying, not in ios-slim

- **`AG_ASYNC_LAYOUTS=0`** in `app.launchEnvironment`, undocumented, stops SwiftUI from working out all its types' layouts at launch: 4.73 to 3.99 s
  of CPU a launch, one measurement. Nothing was left to see in a full run once the app no longer launched for each test.
- **Keep `URLCache` off the disk in tests:** `URLCache.shared = URLCache(memoryCapacity: URLCache.shared.memoryCapacity, diskCapacity: 0)`. Its writes
  were 5.6% of the private app's CPU.
- **Don't look for system alerts before each touch.** XCTest does, 55 ms each, 66 s in a full run. None of 160 runs had met one. The private key
  `doesNotHandleUIInterruptions` on `XCUIApplication` skips it. If an alert does come, the tap fails.
- **End "it must not appear" early.** The source app could say that no request, delay or animation was pending: 17 checks took 25 s of a possible 52.

## Decisions that look odd

- **A command, not a server.** Waiting callers look three times a second, ~1 ms each. A server must be installed, started and upgraded, and when it
  dies everybody stops.
- **Not an MCP server.** Its tool descriptions would sit in every session's context, and CI and people couldn't use it. A skill alone isn't enough
  either: advice doesn't lock a simulator. So there is a skill on top of the command.
- **Injected, not linked.** A package would mean a change in every project before the first second is saved. The price is private API.
- **Python 3.9 and nothing else.** It comes with Xcode. A call costs ~50 ms. Swift would need a binary for each release.
- **Least lane time first, not first come.** Otherwise the agent that starts the most runs gets the most simulators.
- **A new simulator boots twice.** [Slim from the start, launches hung](lessons.md#what-didnt-work). It is ready no later.
- **A stalled test that passes the second time counts as passed.** A plain failure is never retried.
- **Not for** real devices, many Macs, or what only an iPhone shows (performance, push delivery). A slow app stays slow.
