# Set up ios-slim for a project

For a coding agent, in somebody's iOS project. Follow the steps in order. At the end the person knows whether ios-slim is worth keeping
here, and has the times that show it.

**Ask the person before you** change the app or its tests, edit their shell's files, download an iOS runtime, use `sudo`, or commit.
Everything else here is part of the setup, also `~/.cache/ios-slim/config.json`. Leave CI as it is.

## 1. Is it for this project?

Search the project's Swift and Objective-C files, without `Pods`, for `XCUIApplication`.

- **Found:** go on.
- **Not found:** there are no UI tests of Xcode's, and those are what ios-slim makes faster. Stop, change nothing, and [say so](#when-to-stop).
  Flutter, Maestro and Detox tests, and a Mac that several agents share, can still use [its queue](troubleshooting.md#first-run).

## 2. Get it

First see what is there already, and note it for [Undo](#undo): `command -v ios-slim`, a clone, `~/.cache/ios-slim/config.json`, and in the project
`.ios-slim.json` and `.ios-slim/`.

If `command -v ios-slim` finds it, only run `ios-slim doctor`. Otherwise run these. Leave out the first if you have a clone already, and use its path
in the second. A clone inside the project has to move out of it first. Run them, and everything after them, outside your sandbox: ios-slim needs
`~/.cache/ios-slim` and Apple's simulator service.

```sh
git clone https://github.com/ez-gz/ios-slim ~/ios-slim
~/ios-slim/bin/ios-slim doctor
```

**Until `ios-slim` is on `PATH`, use the clone's `bin/ios-slim` by its full path, even after `--`.** The command comes with a skill that
sends the agents of every project on this Mac to ios-slim, so it is installed only once you know that it is worth it. Until then `doctor` says that
the skill is missing: that's fine.

| It prints | Do |
|---|---|
| `WRONG`, and a line below it | What that line says, then `ios-slim doctor` until it exits 0 |
| `doesn't support Intel Macs` | [Stop](#when-to-stop) |
| `the libraries that make tests faster don't build with this Xcode` (exit 0 all the same) | [Stop](#when-to-stop), and report the errors below it |

Now read [the skill](../skills/ios-simulator-tests/SKILL.md), in the clone's `skills/ios-simulator-tests/`: how to run ios-slim in the background, and
what its last line means. `ios-slim --help` ends with the folder of the other pages.

## 3. Choose a UI test class

Take one that passes today, has about 3 to 10 tests, launches the app in each, and taps and waits. Avoid one that asks for permissions, tests
an animation, or needs a server that isn't running. Its name is `Target/Class`: the UI test target, then the `XCTestCase` class.

## 4. Get one run through

If XcodeGen, Tuist or CocoaPods makes the project, write [the settings file](#the-settings-file) first. Then, in the folder with that file, or with
the Xcode project or workspace:

```
ios-slim test Target/Class
```

The first run compiles the app, makes a simulator if needed and checks a library. Ignore its time.

- **`RESULT: passed`:** go on.
- **`RESULT: not run (...)`:** usually a setting is missing. The message says which, and in which file: see [the settings file](#the-settings-file).
  If no scheme has the UI tests in its test action, ask before you change one.
- **`RESULT: failed (build, ...)`:** the lines above it are Xcode's own errors. If the project is usually built with more arguments, put them in
  `"build"`. If it doesn't build without ios-slim either, that is for the project to fix: show the person the errors, and ask before you do.
  Name the fix in your report.
- **`RESULT: failed`:** run it once more with `--without all,slim`, which is as close to Xcode as ios-slim gets. If it fails there too,
  choose another class. If not, find the part with [Is it ios-slim?](troubleshooting.md#is-it-ios-slim).
- **`no test target X in scheme Y`:** ios-slim took the scheme named like the project. `xcodebuild -list -project App.xcodeproj` (or
  `-workspace App.xcworkspace`) names the others. Set `"scheme"` to the one
  with the UI tests.
- **Anything else:** look the message up in [troubleshooting](troubleshooting.md).

## 5. Compare

Run all three, one after the other, and then all three once more:

```
ios-slim test Target/Class --without all
ios-slim test Target/Class --animations on
ios-slim test Target/Class --animations off
```

Near its end each prints a line like `N passed, 0 failed, 0 skipped in W s on 1 simulator (T s of tests)`. Of each command's two T, take the
smaller: a busy Mac only makes a run slower. A difference of less than a tenth is a tie.

- **The second against the first:** faster, go on. Slower, [stop here](#when-to-stop). A tie: go on only if there are several UI test classes, which
  several simulators can share, or several agents on this Mac. Otherwise stop here.
- **The third against the second:** if it was faster and passed both times, put `"animations": "off"` in the settings file. On a tie leave it out. It
  turns off UIKit's animations in the app under test, so a test about an animation will fail. [SwiftUI's need one more
  line](fast-tests.md#turn-animations-off).
- **A test fails in the second or third only:** most likely [it lacks a wait](#7-run-everything).

## 6. One backend for all tests?

`ios-slim test` without a name uses several simulators at once. Look in the UI tests and their launch arguments for a server's address, a fixed
port or a test account. If they all share one, add `"lanes": 1`, or tests will fail at random.

That limits each run, not the Mac. If two checkouts may test at the same time, use the same turn in both from now on:
`ios-slim turn my-backend -- ios-slim test`. Put test options at the end. A project that can start one backend for each simulator
[does that instead](fast-tests.md#test-data-and-a-backend-for-each-simulator) and gets the full speed.

## 7. Run everything

```
ios-slim test
ios-slim test --failed --without all,slim
```

Run the second only if the first says `only those again:`. What fails there too is not ios-slim's doing. What passes there has one of these causes,
as a rule. Ask before you change a test:

- **It reads `.exists`, `.label` or `.count` right after a wait or a tap.** Those return sooner now, before the rest of the screen is there. Keep
  ios-slim's parts and the animations setting as they are, and wait for each element:
  `XCTAssertTrue(app.buttons["save"].waitForExistence(timeout: 10))`.
- **It needs what an earlier test left behind.** Let it make its own.
- **It passes with `--animations on`:** it is about an animation. **With `--lanes 1`:** [tests share something](#6-one-backend-for-all-tests).
  **With `--without slim`:** it needs [a service that is off](troubleshooting.md#a-test-fails).

For anything else see [A test fails](troubleshooting.md#a-test-fails). After a fix run `ios-slim test --failed`. The 35 minutes for tests start
when the run gets its first simulator. If the suite takes longer, raise `"timeout"`, in seconds.

## 8. Keep it

Only if it is worth it. Otherwise go to [When to stop](#when-to-stop). Use the clone you tried, if it isn't at `~/ios-slim`.

```sh
~/ios-slim/bin/ios-slim install
```

This links the command into `~/.local/bin`, and copies the skill into `~/.agents/skills` (and `~/.claude/skills`, if there is a `~/.claude`). If it
says `not replacing …; move it aside`, ask the person whose file that is. If it says that `~/.local/bin` is not on `PATH`, ask before you add its
line to `~/.zshenv`.

Then tell the next agent. Add this to the project's `AGENTS.md`, or to `CLAUDE.md` if there is only that. If there is neither, make the one that your
tool reads.

```
If this Mac has `ios-slim`, run iOS tests with `ios-slim test`, never `xcodebuild test`. For any other use of a simulator: `ios-slim run -- COMMAND`.
```

If you needed `ios-slim turn` in step 6, write that whole command instead.

## 9. Report

Fill this in, with the numbers you saw and nothing rounded in ios-slim's favor:

| | s of tests | s in all | Passed, failed |
|---|---|---|---|
| `Target/Class`, no libraries (`--without all`) | | | |
| with ios-slim, animations on | | | |
| … and animations off | | | |
| Everything, on N simulators | | | |

Then say:

- whether you would keep it, and why;
- what you had to fix before the project built. The summary's times don't include the build or the wait for a simulator;
- each test that failed, and whether it also fails with `--without all,slim`;
- every file you added or changed (`git status --short`), and that nothing is committed;
- if `ios-slim` isn't on `PATH` yet: ask whether you may add the line from step 8 to `~/.zshenv`. Without it the next agent won't find the command;
- what is on the Mac now: `~/ios-slim`, the command, the skill that agents in other projects see too, and simulators called `ios-slim 1` and so on;
- the versions of Xcode and iOS, if [nobody has tried them yet](troubleshooting.md#tried-and-not-tried);
- the offer below, if most tests launch the app.

### Offer: start the app over instead of launching it

Don't do this without a yes. In the demo app it was the largest saving: about 5 s for each test but the first of each
simulator. Multiply that by the number of UI tests, divide by the number of simulators, and say that it is an estimate.

**It costs** one file in the app, [`kit/SlimReset.swift`](../kit/SlimReset.swift), and one call, at the root view or in the scene delegate. Both do
nothing in a release build. Somebody also has to write and maintain the reset: it must clear all that the app keeps in memory, on disk and
in the keychain. What it forgets leaks into the next test. An app with much global state is a poor fit.

After a yes, follow [Start over instead of launching](fast-tests.md#start-over-instead-of-launching-the-app). Then run everything three times:
`ios-slim test`, `ios-slim test --backwards`, and `ios-slim test --without session`. All three should pass. In the first two, check how many tests
[started over, or why there's no count](troubleshooting.md#the-app-is-launched-for-each-test-though-you-use-slimreset). A pass only in the last
points to something the reset forgets, or to [a race in the app](troubleshooting.md#a-test-fails). A failure only in the second suggests a test
needs what another left behind. If animations were a tie in step 5, compare them again: they count for more now.

## The settings file

`.ios-slim.json` is one JSON object, in the folder where you run `ios-slim test`. Commit it with the project, once the person agrees. Many projects
need none: ios-slim finds the project and the scheme if there is only one it can be. The examples can be combined.
`~/ios-slim/ios_slim/config.py` explains every setting.

**A plain project.** Name the scheme if there are several, and the test plan (`"plan"`) if the scheme has several. Name slow or special tests that
should run only when asked for.

```json
{"project": "App.xcodeproj", "scheme": "App", "animations": "off", "skip": ["AppUITests/ScreenshotTests"]}
```

**A workspace, with or without CocoaPods.** Name the workspace, not the project. Leave out `"prepare"` if there are no pods, or if `Pods` is in git.
With the file at the top of the repository and the app in `ios/`, write `"ios/App.xcworkspace"` and `"cd ios && pod install"`.

```json
{"workspace": "App.xcworkspace", "scheme": "App", "prepare": "pod install"}
```

**XcodeGen or Tuist.** `"prepare"` is the command that makes the project. It must not open Xcode. It runs the first time, and again when files come
or go or the project's definition changes. The scheme needs the UI tests in its test action.

```json
{"prepare": "xcodegen generate", "project": "App.xcodeproj", "scheme": "App"}
```

```json
{"prepare": "tuist generate --no-open", "workspace": "App.xcworkspace", "scheme": "App"}
```

**Tests that share one backend, account or port.**

```json
{"scheme": "App", "lanes": 1}
```

**More arguments for the build**, such as those the project's CI uses. ios-slim already passes the project, scheme, test plan, destination and
derived data. These flags skip checks when listing schemes and building. Review the macros and plugins in Xcode and ask the user before trusting them:

```json
{"scheme": "App", "build": ["-skipMacroValidation", "-skipPackagePluginValidation"]}
```

## When to stop

Say that ios-slim isn't worth it here, with the reason and the numbers you have, and [undo what you did](#undo), if

- the project has no UI tests of Xcode's, or hardly any;
- [the comparison](#5-compare) says stop: ios-slim is slower, or it is a tie and there is nothing to share simulators between;
- a class passes with `--without all,slim`, fails without it, and leaving out one part doesn't help;
- the project needs code coverage, the `.xcresult` or a real device from these runs;
- `ios-slim doctor` can't get to exit 0, or the Mac has an Intel processor.

If only one person or agent tests on this Mac, mention `xcodebuild test -parallel-testing-enabled YES` too. It needs no install. With the demo's
14 tests [it took 164 s on two simulators](evidence.md#against-plain-xcode). ios-slim took 113 s on one with nothing changed, and 23 s on two with
animations off and an app that resets itself. In a suite of half an hour Xcode's way does better than that.

## Undo

Remove only what you made in this setup. A file that was there before gets its old content back.

**In the project:** `.ios-slim.json`, the line in `AGENTS.md` or `CLAUDE.md`, `SlimReset.swift` and the call to it, and `.ios-slim/`, unless somebody
used ios-slim here before.

**On the Mac:** if ios-slim was installed before you came, leave it, its clone and its `config.json` alone. If you brought it, and no other project
uses it by now, run `ios-slim uninstall`, or `~/ios-slim/bin/ios-slim uninstall` if you only tried it: it removes the simulators it made, the command,
the skill and its files. Then delete the clone, the line in `~/.zshenv` and `~/.cache/ios-slim/config.json`, each only if you made it.
