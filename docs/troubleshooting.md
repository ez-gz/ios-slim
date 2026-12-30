# Troubleshooting

For whoever has a message or a symptom. Search this page for the words of the message, without its names and numbers.

[First run](#first-run) · [Waiting](#waiting) · [A simulator doesn't come up](#a-simulator-doesnt-come-up) · [A test fails](#a-test-fails) · [PROBLEM
lines](#problem-lines) · [Stalls](#stalls) · [Is it ios-slim?](#is-it-ios-slim) · [The Mac protects itself](#the-mac-protects-itself) · [A new Xcode
or iOS](#a-new-xcode-or-ios) · [Tried and not tried](#tried-and-not-tried) · [CI](#ci) · [Removing it](#removing-it)

```
ios-slim         # who has which simulator, who waits, and why no more open
ios-slim doctor  # what is missing, how busy the Mac is, and which runs were stopped to protect it (exit 0: go ahead)
```

Each run prints its folder, `.ios-slim/runs/<run>`. The last ten are kept. N is the simulator's number, not always 1:

| File | What |
|---|---|
| `result.json`, `junit.xml` | Every test's state, time and errors. Missing if the run was stopped |
| `failures/` | What was on the screen. The text lists hidden elements too, the picture shows what is visible. Only if something failed or stalled |
| `lane-N.log` | What `xcodebuild` said |
| `lane-N.env.log` | What your `lane.up` said |

A build's output is in `.ios-slim/build.log`, that of `"prepare"` in `.ios-slim/prepare.log`.

## First run

- **`command not found: ios-slim`:** run `~/ios-slim/bin/ios-slim install`, and add the line it prints to `~/.zshenv`. Agents' shells don't read
  `~/.zshrc`.
- **`python3` is missing:** the user has to run `sudo xcode-select -s /Applications/Xcode.app`.
- **`this shell is sandboxed`, or `CoreSimulatorService`:** run the command outside the sandbox. Don't set `IOS_SLIM_HOME` to get around it: a second
  queue takes simulators that others are using.
- **`no .xcodeproj or .xcworkspace in`, `more than one Xcode project`, `which scheme?`:** run it where the project is, or put `"project"` or
  `"workspace"`, and `"scheme"`, in `.ios-slim.json`. The `run:` line says which scheme it took.
- **`test plans (`:** the scheme has several. Say `--plan NAME`, or set `"plan"`.
- **Repeat until failure or retry on failure:** use `xcodebuild test`. `ios-slim test --repeat N` asks for a fixed number of rounds.
- **Parallel or random order:** ios-slim turns off Xcode's parallel runners and sorts UI classes. For Xcode's order use `xcodebuild test`.
- **Two test targets with the same target or product name:** use separate schemes or give them different names.
- **Watch tests:** ios-slim lends an iOS simulator, not a paired watch. Use Xcode for tests that need the watch.
- **Rosetta-only dependencies:** the simulator build is arm64. Get arm64 simulator builds of the dependencies or use Xcode.
- **A tool makes the project:** set `"prepare"`, e.g. `"xcodegen generate"`, `"tuist generate --no-open"` or `"cd ios && pod install"`.
- **`has no tests to run; add a test target to its Test action`:** the scheme needs a target with XCTest, XCUITest or Swift Testing there.
- **`no iOS simulator runtime here has an`:** `xcodebuild -downloadPlatform iOS` is a large download. Or name a device that you have: `"device"` in
  `~/.cache/ios-slim/config.json`.
- **It is slow, or your shell's time limit ends it:** the first run compiles the app and ios-slim's libraries, makes simulators (about 50 s each), and
  ends with `checking the speed library with` (about 40 s). Run it in the background, and don't judge the speed by it.
- **A Swift package without an Xcode project:** `ios-slim run -- sh -c 'xcodebuild test -scheme MyPkg -destination "id=$SIM_UDID"'`. Keep the single
  quotes.
- **Flutter:** `ios-slim run -- sh -c 'flutter test integration_test -d "$SIM_UDID"'`. For Maestro or Detox put its own command inside the quotes.

## Waiting

Every wait ends by itself. Starting again gains nothing.

- **`another run in this folder is going`:** a second build would replace the first one's app. For two runs at once, use a second checkout.
- **`waiting for the build turn`:** builds take turns on a Mac.
- **`waiting for a simulator`:** what follows `no more for now:` is why no other one opens. `CPU only` and `of memory free (need` mean that the Mac is
  busy, `memory is short` that one simulator at most is lent.
- **It waits though nobody else is there:** a busy Mac gives you the first simulator after two minutes. If the Mac is in trouble, it doesn't:
  `ios-slim doctor` says so.

## A simulator doesn't come up

`did not come up:` is followed by the reason. After three, the run ends with `three simulators did not come up`.

- **`lane.up failed`:** your own command. `lane-N.env.log` has its output. It has 10 minutes.
- **`did not boot`:** after a restart of the Mac, iOS takes a minute to be there. `CoreSimulator is out of date` needs
  `sudo xcodebuild -runFirstLaunch`. If it keeps saying `failed to bless service hub`, Apple's simulator service has to be restarted, which **stops
  every simulator on the Mac**, also those that ios-slim doesn't know of. Ask the user first:
  `xcrun simctl shutdown all && killall -9 com.apple.CoreSimulator.CoreSimulatorService`.
- **`isn't what it was in the iOS versions ios-slim knows`:** iOS keeps its list of services in another way now, and ios-slim won't touch it. Report
  it. Until then use `xcodebuild test`: `--without slim` reads that list too.
- **`can't read which iOS services are on`:** the run goes on, maybe slower. Report it.
- **`restarting the simulator to change`:** normal, if it isn't in every run. A project needs a service that was off, or `--without slim` came or
  went.

## A test fails

`ios-slim test Target/Class/test --without all` runs it nearly as Xcode would. If it passes there, look at the line that failed first.

**It reads `.exists`, `.label` or `.count` right after a wait or a tap.** Probably the commonest cause. Waits and taps return sooner with ios-slim,
and sooner still with animations off, so the rest of the screen may not be there yet. Wait for each element with `waitForExistence`, and for a text or
a number [as an element that has it](fast-tests.md#wait-for-what-you-need-never-sleep). If it is something else, see [Is it
ios-slim?](#is-it-ios-slim).

**The log's last summary says 0 failures, but `RESULT: failed`:** believe `RESULT`. After a crash XCTest starts again, and that summary is only about
what came after. Crash reports are in `~/Library/Logs/DiagnosticReports`.

**`Critical process Demo crashed in (null)`:** Xcode blames each running test for a crash of any app with that name on the Mac. ios-slim [leaves out
those of other simulators](how-it-works.md#crashes-on-other-simulators-dont-count), so here the test's own app crashed. With `--without all` or
`xcodebuild` it may have been another run's.

**It fails only sometimes, or only in a whole run.** Run its class alone. Try `--lanes 1`, `--backwards` and `--repeat 15` in separate runs:

| What you see | Why |
|---|---|
| Fails alone, or with `--backwards` or `--share tests` | It needs data that an earlier test made. Let it make its own |
| A tap after `typeText` hits the wrong row | The search came back and the list moved after the test had found the row. First wait for what only the finished search shows |
| Passes with `--lanes 1` | Simulators share a backend, account, port or `/tmp` file. One for each with `lane.up`, or `"lanes": 1` |
| Passes with `--without session` | Your `SlimReset` leaves something behind: a cache, the keychain, files, a `static let` |
| The same, and the reset is complete | A race in the app that the 6 s of a launch had hidden, such as a second load that replaces what is on the screen. Fix the app: a quick user meets it too |
| Fails now and then in every way | [Timing](fast-tests.md#finding-what-is-slow-and-fixing-flakes) |

### A tap does nothing

The failure's text file begins with the last taps. In `lane-N.log`:

- **`lost tap, made again`:** the app said that nothing happened, and ios-slim tapped again. The report lists it under `taps the app lost:`. Always
  the same button? The app rebuilds it while it is tapped.
- **`lost tap, gone since`:** the button had gone or couldn't be hit, so there was no second tap.
- **`a button stayed covered for 3 s`:** something is in front of it. Look at the picture.
- **`a tap failed:`:** XCTest refused it after the test had gone on. `--without taps` makes the test fail on the line of the tap.

### The app is launched for each test though you use `SlimReset`

For example, `started over instead of launching: 12 of 13 UI tests`. The first on each simulator is always launched. So is an app that crashed, and
whatever a test launches a second time or after `app.terminate()`.

| It says | Why |
|---|---|
| No such line | `.slimResets` isn't on the root view, or `SlimReset.listen` isn't called; the build has no `DEBUG`; `session` is in `without`; or no simulator ran a second UI test |
| `didn't manage to`, and `(not heard)` in `lane-N.log` | The main thread didn't answer for 8 s |
| The same with `(heard)` | It took more than 17 s, a sheet didn't close in 5 s, or the app has a second window |

### It tests old code, or builds every time

- **It builds every time:** `git status --short` shows files that the tests themselves change. Put them in `.gitignore`, or in `"ignore"`, which
  replaces the default, `["*.md"]`. In a monorepo, leave out what isn't the app's: `"../../web/*"`.
- **It tests old code:** a file that git ignores and only a script of yours reads isn't seen, nor code outside the repository that the Xcode project
  doesn't name as a local package. Delete `.ios-slim/built.json` after changing it.

## PROBLEM lines

A `PROBLEM` fails the run even if every test that ran passed.

- **`not everything ran, only`:** a class has more tests than ran. See in `lane-N.log` where that class stops.
- **`no such test, or it never ran`:** a misspelled name, or a file that isn't in the Xcode project. Swift Testing's names end in `()`:
  `'Target/Suite/test()'`, in quotes for the shell. If it names a whole target, `lane-N.log` has nothing of it: see there how far `xcodebuild` came.
- **`couldn't read Xcode's result bundle`:** you named a Swift suite or test, two have the same name, or the test plan has several configurations, and
  only that bundle says what ran. Run it again, or one whole target.
- **`tests were skipped, so nothing was tested`:** often the backend that the tests look for is down.
- **`no test ran`, or `though no test failed`:** `xcodebuild` itself failed, for example to install or start something. Its reason is in `lane-N.log`.
- **`the test runner crashed three times`:** it would crash in every test. The last one is named, and the reports are in
  `~/Library/Logs/DiagnosticReports`.
- **``(`timeout` in .ios-slim.json)``:** the whole run took longer than `"timeout"`, 2100 s unless you set it. It counts from the first simulator.
- **`took longer than a test may`:** one test took longer than `"allowance"`, 180 s unless you set it.
- **`request` … `failed`:** your `"request"` command failed. That fails the run even if the test ignored it.
- **`was still going`, about a `request`:** the test went on without its answer. Give `slimHost` a longer `timeout`.
- **`ran fewer than the`:** a crash or the time limit cut `--repeat` short, or a configuration of the test plan didn't run the test.
- **`nothing ran backwards`:** `--backwards` works for UI tests with XCTest only, and not when the library is left out.

## Stalls

`stalled: TEST (WHY, after STEP); trying it once more. Picture: PATH`. Open the picture:

- **A system alert is in front of the app.** It outlives the app. [Don't ask for permissions](fast-tests.md#start-in-the-state-the-test-is-about) when
  under test, or close it in the test:
  `let alert = XCUIApplication(bundleIdentifier: "com.apple.springboard").alerts.firstMatch; if alert.exists { alert.buttons.firstMatch.tap() }`
- **`the app never went idle`:** usually an animation without an end. Set `"animations": "off"`, and stop SwiftUI's endless ones under test. Or the
  main thread is blocked: `sample APPNAME 5` while it hangs says where.
- **`the test runner said nothing`:** a `sleep` or long work in the test. If it must be, raise `"silence"`.

`stalled once and passed the second time` counts as passed. Mention it all the same.

## Is it ios-slim?

If a test passes with `--without all` and fails without it, first see whether [it lacks a wait](#a-test-fails): it then passes without `waits` or with
animations on, and still the test is wrong. Otherwise leave out one part at a time. `--failed` forgets nothing meanwhile: these runs are trials.

| `--without` | What it turns off |
|---|---|
| `waits` | Looking when the screen has changed instead of once a second, `exists` by the first match, idle without waiting for animations |
| `taps` | Waiting for a still, uncovered, enabled button or a late label, ending taps early, repeating lost taps, and all of `waits` |
| `scroll` | Moving a swiped list near where it would stop |
| `session` | Starting the app over instead of launching it |
| `speed` | Faster Swift lookups, screen reads and library searches, no typing statistics, no accessibility in the test runner, ignoring crashes on other simulators |
| `slim` | Turning off iOS services (restarts the simulator if they were off) |
| none, but `--animations on` | Overrides `"animations": "off"`: UIKit can animate again and XCTest waits for animations |

**`--without all` still uses a slim simulator.** `--without all,slim` doesn't, and is as close to Xcode as ios-slim gets. If it fails there too, run
`xcodebuild test` on a simulator of your own before you say whose fault it is.

**It works only `--without slim`:** the app needs a service that is off. Find its group with `ios-slim slim --list` and set `{"keep": ["search"]}`,
say, in `.ios-slim.json`. All projects on the Mac then keep it. `ios-slim run` doesn't look into your app, so name what it needs in `"keep"` there.

## The Mac protects itself

`stopped this run to protect the Mac:` is followed by the reason. Start again only when `ios-slim doctor` exits 0.

- **`has been frozen in the kernel`:** [a bug in macOS](how-it-works.md#what-keeps-the-mac-alive). Each time so far the Mac crashed within half an
  hour. The user should save their work and restart it now. An agent tells them, and doesn't restart it.
- **`critical memory pressure`, `% of memory free`, `the screen has stopped responding`:** `ios-slim off` shuts down idle simulators.
  `ios-slim doctor` names booted ones that aren't ios-slim's; ask their owner. If it happens again, set a lower `"lanes"` in
  `~/.cache/ios-slim/config.json`.
- **Typing stutters:** a lower `"lanes"` too, and `ios-slim turn build -- COMMAND` for other large builds.

`not finished (stopped by a signal)` without `the reason is above`: not the Mac's guard. You, your tool or its time limit stopped it.

## A new Xcode or iOS

The tests still count, most of them are only slower. Please report the line.

- **`these speedups don't fit this Xcode or iOS and were left out`:** the parts it names. `all in the test runner (it didn't load the library)` is
  everything on that side.
- **`the libraries that make tests faster don't build with this Xcode`:** the run goes on without them, on one simulator.
- **`could not check it, so it stays off`:** the speed library. The next run tries again.
- **`and stays off, until you delete`:** the speed library failed its check with this iOS. Leave it off.
- **`couldn't check the full Swift Testing names`:** the result counts. The report has the tests' short names.

To check the waiting, run `IOS_SLIM_CHANGES=audit ios-slim test` and look for `changes audit: MISSED` in `lane-N.log`. A few are normal (2 of 272
here, both system alerts). With many, use `--without waits` and report it.

## Tried and not tried

| | Tried | Not tried |
|---|---|---|
| Mac | M1 Max with 32 GB. GitHub's `macos-26` runner with 3 cores: 2.6 times as fast there | Any other |
| Xcode | 27.3, 26.6 | Others |
| Simulator | iPhone with iOS 27.2 or 26.5 | Other versions, iPad |
| CI | GitHub Actions | Xcode Cloud and others |

[What ran on GitHub's Mac](evidence.md#another-mac-githubs). Intel Macs don't work. With anything else, run `ios-slim doctor`,
then one class with and without `--without all`, and report what differs.

## CI

Use an account with a writable home directory. Without a login session, check that `xcrun simctl list` works as that account first.

Set `{"off": 0}` in `~/.cache/ios-slim/config.json` to disable the shutdown timer. Keep that folder between jobs if you can.
Otherwise add `--without speed`: the speed library is used only from the second run on, and the first one pays for its check.
Upload `junit.xml`. On a small machine that is always busy, add `"idle": 0`
and `"free": 0`, or it may wait two minutes for its simulator. `.github/workflows/test.yml` is how ios-slim tests itself.

## Removing it

`ios-slim uninstall` removes the simulators it made, its skill, its command and its files. It says what is left: the clone, your `config.json`, and
`.ios-slim` and `.ios-slim.json` in your projects. If a project's `lane.down` hasn't run yet, it stops and says what to do.
