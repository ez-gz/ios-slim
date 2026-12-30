# ios-slim

Runs the iOS UI tests you already have **up to 6 times as fast**, and lets all your coding agents share one Mac's simulators.

On the demo app that is 1.7 times with nothing changed in your project, and 6.3 times with a setting and one file added to the app.

<p align="center"><img width="400" src="docs/images/side-by-side.gif" alt="Two simulators side by side run the same 14 tests. ios-slim test is done after 30 s, xcodebuild test after 170 s."></p>

One run of the 14 tests of a small [demo app](examples/Demo), filmed and shown 8 times as fast. The averages of three runs are below. The right
side is the fourth bar: animations are off, and the app resets itself instead of being launched for each test.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/speed-dark.svg">
  <img src="docs/images/speed-light.svg" alt="Time from the command to the result, 14 tests: xcodebuild test 194 s, on 2 simulators 164 s; ios-slim with the app unchanged 113 s, with animations off and an app that resets itself 31 s, the same on 2 simulators 23 s.">
</picture>

- **With nothing changed in your project** you get the third bar. In the simulator only, ios-slim loads a library into the test runner and one into
  the app. They cut the waiting that XCTest does between two steps.
- **For the fourth,** put `{"animations": "off"}` into `.ios-slim.json` and [one file](kit/SlimReset.swift) into your app, and write a function that
  clears what the app remembers. What that misses leaks into the next test. In a release build the file does nothing.
- **Several agents at once, each on its own app:** three that started together had their results after 55 s on average, instead of 237 s with
  `xcodebuild test` and a simulator each. Two of the three apps could reset themselves. With nothing changed in any it was 136 s. When all three
  used one simulator without a queue, more than half of the tests failed. [How that was measured](docs/evidence.md#three-agents-three-apps).
- **More simulators at once:** on four, 71 tests took 222 s with nothing changed and 185 s with animations off. Xcode's parallel testing took 509 s.
  Two simulators with ios-slim were faster than six with Xcode. After the fourth, more bring little to either. [All the
  numbers](docs/evidence.md#more-simulators).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/simulators-dark.svg">
  <img src="docs/images/simulators-light.svg" alt="Seconds for the same 71 UI tests on 1, 2, 3, 4, 5 and 6 simulators. Xcode: 1203, 682, 585, 509, 510, 468. ios-slim with nothing changed: 665, 360, 268, 222, 203, 200. With animations off: 549, 298, 222, 185, 175, 176.">
</picture>

- **It still finds the bugs.** Of [11 planted in the demo](docs/evidence.md#does-it-find-the-same-bugs), it found 10, and Xcode's timing 11. The
  other is a button whose first tap does nothing: ios-slim taps again, says so in its report, and the test passes.
- **It handles the usual controls.** [71 tests](docs/evidence.md#does-it-handle-every-control) of menus, pickers, swipes, sheets and drags, in UIKit
  and SwiftUI, pass with it as they do with Xcode's timing.
- **A few tests may need a fix.** One that reads `.exists`, `.label` or `.count` right after a tap can fail here, because the tap returns sooner. It
  needs a `waitForExistence`.

On [GitHub's Macs](docs/evidence.md#another-mac-githubs), with their 3 cores, it is 1.2 and 2.6 times instead of 1.7 and 6.3. [The same app made with
UIKit](docs/evidence.md#the-same-app-in-uikit) gains 1.3 and 5.6 times. It is one small app, though: tests that wait little gain less, and nobody has
timed React Native or Flutter. [How it was measured, and what is not proven](docs/evidence.md).

## Set it up

You need a Mac with Apple silicon and Xcode with an iOS simulator. Paste this to your coding agent, in your project:

```
Clone https://github.com/ez-gz/ios-slim to ~/ios-slim, read docs/setup.md in it, and set up ios-slim for this project.
```

It times one of your test classes with ios-slim's speedups on and off, and tells you whether it is worth keeping. It asks before it changes your
app or its tests. [The guide it follows](docs/setup.md) also says how to undo everything.

Or do it yourself. There are no packages, no server and no `sudo`:

```sh
git clone https://github.com/ez-gz/ios-slim ~/ios-slim
cd /path/to/your/app              # the folder with the Xcode project or workspace
~/ios-slim/bin/ios-slim test      # the first run also makes its simulators and checks them: time the next
~/ios-slim/bin/ios-slim install   # to keep it: links the command and tells your agents. Again after a git pull
```

With several schemes it takes the one named like the project, or asks which. If something is missing, a message says which line `.ios-slim.json`
needs.

So far it has run on an M1 Max and on GitHub's Macs, with Xcode 27.3 and 26.6 ([tried and not tried](docs/troubleshooting.md#tried-and-not-tried)).

## Use

```sh
ios-slim test                            # all tests of the scheme; builds first if something changed
ios-slim test AppUITests/LoginTests      # one class
ios-slim test --failed                   # only what still fails
ios-slim test --without all,slim         # as close to Xcode as it gets: is ios-slim the cause of a failure?
ios-slim run -- ./my-tests.sh            # lends any other tool a simulator, its id in $SIM_UDID
ios-slim                                 # who has which simulator, and who waits
```

It runs XCTest, XCUITest and Swift Testing; only XCUITests get faster. When a UI test fails, your agent sees this, and the
text file lists what was on the screen:

```
FAILED DemoUITests/BrowseUITests/testBooksLoad (0.3 s)
  ~/app/UITests/BooksUITests.swift:9: failed - on purpose
  on the screen then: ~/app/.ios-slim/runs/20261229-011159-56119/failures/BrowseUITests.testBooksLoad.txt (and .png)

3 passed, 1 failed, 0 skipped in 14 s on 1 simulator (10 s of tests)
only those again: ios-slim test --failed
RESULT: failed
```

The last line is `RESULT: passed` only if no test you asked for failed or went missing. Where that is safe, a test that stalls gets a second try,
and a tap that the app says was lost is made again. The report names both.

## How it gets faster

- **Tests wait for changes, not for time.** XCTest looks about once a second, ios-slim when the app's screen has changed.
- **The app starts over instead of being launched** for each test, if you give it [one
  file](docs/fast-tests.md#start-over-instead-of-launching-the-app).
- **Several simulators share the test classes**, as many as the Mac has room for.
- **Up to 90 iOS services that tests don't need are off** in the simulators.
- **Agents take turns.** Whoever has used the simulators least goes first, and a killed run gives its simulator back.

[How it works](docs/how-it-works.md) has every technique with what it gained, and why you can trust a pass.

## Next to other tools

What each says it does, read in December 2026. None of the others was timed here. No other tool we found does both of the first two columns.

| | Makes XCUITests you have faster | Shares a Mac between agents | It needs |
|---|---|---|---|
| **ios-slim** | Yes: the waits, the launches, several simulators | Yes: a fair queue for simulators and builds | A git clone, no server |
| [Simlock](https://github.com/callstackincubator/simlock) | No, it lends a device to your own command | Yes, also Android, phones and several Macs | Node, and a service in the background |
| [simslim](https://github.com/MobAI-App/simslim) | No, it makes simulators take less memory | No queue, but more simulators fit | Homebrew or Go |
| [Marathon](https://github.com/MarathonLabs/marathon), [Mendoza](https://github.com/Subito-it/Mendoza) | With more simulators, or more Macs | No | A configuration; Marathon also Java 17 |
| [EarlGrey](https://github.com/google/EarlGrey) | It waits for the app itself, in tests written for it | No | Its own API in your tests |

**Use something else** in these cases:

| You have | Use |
|---|---|
| One long suite, one person, enough memory | `xcodebuild test -parallel-testing-enabled YES`: nothing to install, try it first |
| Agents that only need a simulator each, or several Macs, or Android | [Simlock](https://github.com/callstackincubator/simlock) |
| Too little memory, and your own way of running tests | [simslim](https://github.com/MobAI-App/simslim) |
| One suite over several Macs you own | [Marathon](https://github.com/MarathonLabs/marathon) or [Mendoza](https://github.com/Subito-it/Mendoza) |
| Code coverage, the `.xcresult`, or tests on a real device | `xcodebuild test`: ios-slim gives you none of them |

## What it does to your Mac

- **Loads two libraries** into the app and the test runner while tests run. They replace private methods of XCTest and UIKit, a few of other Apple
  frameworks, and four functions of the Swift runtime and the system's loader, so a new Xcode can break a part. That part is then left out and named.
  What you build and ship doesn't contain them.
- **Makes simulators** called `ios-slim 1`, `ios-slim 2` and so on. It knows them by their names and leaves all
  others alone. They shut down half an hour after the last run.
- **Tells your agents,** in every project on this Mac, so that they share the simulators. `install` copies a
  [skill](skills/ios-simulator-tests/SKILL.md) to `~/.agents/skills` and, if `~/.claude` exists, `~/.claude/skills`. It links the command into
  `~/.local/bin`.
- **Writes** to `.ios-slim/` in your project (ignored by git), `~/.cache/ios-slim` and `/tmp`.
- **Keeps the Mac awake** while tests run, and stops a test run if memory gets very short or the screen stops answering.

`ios-slim uninstall` removes the simulators, the skill, the command and its files, and says what is left.

## More

[Troubleshooting](docs/troubleshooting.md) · [Writing fast UI tests](docs/fast-tests.md) · [What didn't work](docs/lessons.md) ·
[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

MIT. Turning services off before the boot, and part of the list, come from [simslim](https://github.com/MobAI-App/simslim): [credits](CREDITS.md).
