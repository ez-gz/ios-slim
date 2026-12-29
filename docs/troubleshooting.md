# Troubleshooting

```
ios-slim         who has which simulator, who waits, and why no more open
ios-slim doctor  what is missing, how busy the Mac is, and which runs were stopped to protect it (exit 0: go ahead)
```

Each run prints its folder, `.ios-slim/runs/<run>`. The last ten are kept:

| File | What |
|---|---|
| `result.json`, `junit.xml` | Every test's state, time and errors |
| `failures/` | What was on the screen: text and picture |
| `lane-1.log` | What `xcodebuild` said on the first simulator |
| `lane-1.env.log` | What your `lane.up` said |

## First run

- **`command not found: ios-slim`:** run `~/ios-slim/bin/ios-slim install`, and add the line it prints to `~/.zshenv`. Agents' shells don't
  read `~/.zshrc`.
- **`python3` is missing:** the user has to run `sudo xcode-select -s /Applications/Xcode.app`.
- **`this shell is sandboxed`, or `CoreSimulatorService`:** run the command outside the sandbox. Don't set `IOS_SLIM_HOME` to get around it: a
  second queue takes simulators that others are using.
- **No project, several projects, or `which scheme?`:** run it where the project is, or put `"project"` or `"workspace"`, and `"scheme"`, in
  `.ios-slim.json`. Several test plans: `--plan NAME`, or `"plan"`. The `run:` line says which scheme it took.
- **A tool makes the project:** set `"prepare"`, e.g. `"xcodegen generate"`, `"tuist generate --no-open"` or `"cd ios && pod install"`.
- **It is slow, or your shell's time limit ends it:** the first run compiles the app and ios-slim's libraries, makes simulators (about 50 s
  each), and checks the speed library afterwards (about 40 s). Run it in the background, and don't judge the speed by it.
- **It waits though nobody else is there:** a busy Mac gets its first simulator after two minutes at the latest, unless memory is short.
- **No iOS for the simulator:** `xcodebuild -downloadPlatform iOS` is a large download. Or name a device that you have:
  `"device"` in `~/.cache/ios-slim/config.json`.
- **No test target:** the scheme's Test action needs one with XCTest, XCUITest or Swift Testing.
- **A Swift package without an Xcode project:** `ios-slim run -- sh -c 'xcodebuild test -scheme MyPkg -destination "id=$SIM_UDID"'`. Keep the
  single quotes.
- **Flutter, Maestro, Detox:** `ios-slim run -- sh -c 'flutter test integration_test -d "$SIM_UDID"'`. `ios-slim test` runs Xcode's tests only.

## A test fails

`ios-slim test Target/Class/test --without all` runs it as Xcode would. If it fails there too, it isn't ios-slim. If not, see
[Is it ios-slim?](#is-it-ios-slim).

**The log's last summary says 0 failures, but `RESULT: failed`:** believe `RESULT`. After a crash XCTest starts again, and that summary is only
about what came after. Crash reports are in `~/Library/Logs/DiagnosticReports`.

**It fails only sometimes, or only in a whole run.** Run its class alone, then with `--lanes 1`, `--backwards` and `--repeat 15`:

| What you see | Why |
|---|---|
| Fails alone, or with `--backwards` or `--share tests` | It needs data that an earlier test made. Let it make its own |
| Passes with `--lanes 1` | Simulators share a backend, account, port or `/tmp` file. One for each with `lane.up`, or `"lanes": 1` |
| Passes with `--without session` | Your `SlimReset` leaves something behind: a cache, the keychain, files, a `static let` |
| Fails now and then in every way | [Timing](fast-tests.md#finding-what-is-slow-and-fixing-flakes) |

**The app is launched for each test though you use `SlimReset`.** Look for `start over` in `lane-1.log`:

| Log | Why |
|---|---|
| Nothing | `.slimResets` isn't on the root view, the build has no `DEBUG`, or `session` is in `without` |
| `didn't start over (not heard)` | The main thread didn't answer for 8 s after a test |
| `didn't start over (heard)` | The reset took more than 17 s, a sheet didn't close in 5 s, or the app has a second window |

A second `launch()` in a test, or one after `app.terminate()`, is always a real one.

**A tap does nothing.** The failure's text file begins with the last taps. In `lane-1.log`:

- `lost tap, made again`: the app said that nothing happened, and ios-slim tapped again. Always the same button? The app rebuilds it while
  it is tapped.
- `a button stayed covered for 3 s`: something is in front of it. Look at the picture.
- `a tap failed`: XCTest refused it after the test had gone on. `--without taps` makes the test fail on the line of the tap.

**It tests old code, or builds every time.** `git status --short` shows files that the tests themselves change: put them in `.gitignore`, or in
`"ignore"` (which replaces the default, `["*.md"]`). In a monorepo, leave out what isn't the app's: `"../../web/*"`. Code in a submodule or
another repository isn't seen: delete `.ios-slim/built.json` after changing it.

**`no such test, or it never ran`:** a misspelled name, or a file that isn't in the Xcode project. Swift Testing's names end in `()`:
`Target/Suite/test()`.

**`all N tests were skipped`:** nothing was tested, so it is no pass. Often the backend that the tests look for is down.

## Stalls

`stalled: … trying it once more. Picture: PATH`. Open the picture:

- **A system alert is in front of the app.** It outlives the app. Don't ask for permissions
  [when under test](fast-tests.md#start-in-the-state-the-test-is-about), or close it in the test:
  `let alert = XCUIApplication(bundleIdentifier: "com.apple.springboard").alerts.firstMatch; if alert.exists { alert.buttons.firstMatch.tap() }`
- **`the app never went idle`:** usually an animation without an end. Set `"animations": "off"`, and stop SwiftUI's endless ones under test. Or the
  main thread is blocked: `sample APPNAME 5` while it hangs says where.
- **`the test runner said nothing`:** a `sleep` or long work in the test. If it must be, raise `"silence"`.

## Waiting

- **`another run in this folder is going`:** a second build would replace the first one's app. It starts by itself, or use a second checkout.
- **`waiting for the build turn`:** builds take turns on a Mac.
- **`waiting for a simulator`:** it starts by itself, and starting it again gains nothing. `ios-slim` says why no more open.
- **A simulator doesn't boot:** after a restart of the Mac, iOS takes a minute to be there. `CoreSimulator is out of date` needs
  `sudo xcodebuild -runFirstLaunch`. If it keeps saying `failed to bless service hub`, wait until `ios-slim` shows nobody, then
  `xcrun simctl shutdown all && killall -9 com.apple.CoreSimulator.CoreSimulatorService`.

## The Mac protects itself

`stopped this run to protect the Mac: WHY`. Start again only when `ios-slim doctor` exits 0.

- **`process N has been frozen in the kernel`:** [a bug in macOS](how-it-works.md#what-keeps-the-mac-alive). It will restart by itself within
  half an hour. Save your work and restart it now.
- **Memory is short, or the screen doesn't answer:** `ios-slim off` shuts down idle simulators, `ios-slim doctor` names booted ones that aren't
  ios-slim's (ask their owner). If it happens again, set a lower `"lanes"` in `~/.cache/ios-slim/config.json`.
- **Typing stutters:** a lower `"lanes"` too, and `ios-slim turn build -- COMMAND` for other large builds. The load average says nothing: it
  can be over 50 on a Mac that is half idle.

## Tried and not tried

| | Tried | Not tried |
|---|---|---|
| Mac | One M1 Max with 32 GB | Any other chip, 8 or 16 GB, virtual machines |
| Xcode | 27.3 | 26, 27.0 to 27.2 |
| Simulator | iPhone with iOS 27.2 | iOS 26 and older, iPad |
| CI | Nothing | GitHub's Macs, Xcode Cloud |

Intel Macs don't work. With anything else, run `ios-slim doctor`, then one class with and without `--without all`, and report what differs.

In CI, set `{"off": 0}` in `~/.cache/ios-slim/config.json`, keep that folder between jobs if you can (else add `--without speed`, which saves its
check), and upload `junit.xml`.

**After a new Xcode or iOS,** a run may end with `these speedups don't fit this Xcode or iOS and were left out: …`. Its tests count all the same,
they are only slower. Please report that line. To check the waiting too, run `IOS_SLIM_CHANGES=audit ios-slim test` and look for
`changes audit: MISSED` in `lane-1.log`: a few are normal (2 of 272 here, both system alerts). With many, use `--without waits` and report it.

## Is it ios-slim?

If a test passes with `--without all` and fails without it, leave out one part at a time:

| `--without` | What it turns off |
|---|---|
| `waits` | Looking when the screen has changed, instead of once a second |
| `taps` | Waiting until a button is still and uncovered, not waiting after the tap, tapping again if it was lost |
| `scroll` | Long swiped lists jumping to their end |
| `session` | Starting the app over instead of launching it |
| `speed` | Faster answers from the Swift runtime, no typing statistics, no accessibility in the test runner |
| `slim` | Turning off iOS services (restarts the simulator) |

`--without all,slim` is as close to Xcode as it gets. If something works only `--without slim`, the app needs a service that is off: find its
group with `ios-slim slim --list` and set `{"keep": ["search"]}`, say. All projects on the Mac then keep it.

## Removing it

`ios-slim uninstall` removes the simulators it made, its skill, its command and its files, and says what is left: the clone, and `.ios-slim` and
`.ios-slim.json` in your projects. If a project's `lane.down` hasn't run yet, it stops and says so.
