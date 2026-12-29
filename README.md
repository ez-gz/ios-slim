# ios-slim

Runs the iOS UI tests you already have faster, and shares one Mac's simulators between all your coding agents.

<p align="center"><img width="480" src="docs/images/side-by-side.gif" alt="Two simulators side by side run the same 14 tests. ios-slim test is done after 30 s, xcodebuild test after 170 s."></p>

The same 14 tests of a small [demo app](examples/Demo), filmed one after the other on a quiet Mac. The film runs 8 times as fast, the clocks show real
seconds.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/speed-dark.svg">
  <img src="docs/images/speed-light.svg" alt="Time from the command to the result, 14 tests: xcodebuild test 194 s, on 2 simulators 164 s; ios-slim with the app unchanged 113 s, with 1 setting and 1 file added 31 s, the same on 2 simulators 23 s.">
</picture>

- **With nothing changed in your project** you get the third bar: ios-slim stops the waiting that XCTest does between two steps.
- **For the fourth,** put `{"animations": "off"}` into `.ios-slim.json`, and [one file](kit/SlimReset.swift) into your app. The app then starts over in
  place instead of being launched for each test. In a release build the file does nothing.

That is 6 times as fast as Xcode on one simulator, and [2.8 times on GitHub's Macs](docs/evidence.md#another-mac-githubs) with their 3 cores. It is one
small app, though: tests that wait little gain less. [How it was measured, and what is not proven](docs/evidence.md).

## Set it up

You need a Mac with Apple silicon and Xcode with an iOS simulator. Paste this to your coding agent, in your project:

```
Clone https://github.com/ez-gz/ios-slim to ~/ios-slim, read docs/setup.md in it, and set up ios-slim for this project.
```

It times one of your test classes with and without ios-slim, and tells you whether it is worth keeping. It asks before it changes your
app or its tests. [The guide it follows](docs/setup.md) also says how to undo everything.

Or do it yourself. There are no packages, no server and no `sudo`:

```sh
git clone https://github.com/ez-gz/ios-slim ~/ios-slim
~/ios-slim/bin/ios-slim install   # also after a git pull, to update
cd /path/to/your/app              # the folder with the Xcode project or workspace
ios-slim test
```

If the project has several schemes, or XcodeGen or Tuist makes it, a message says which line `.ios-slim.json` needs.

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

It runs XCTest, XCUITest and Swift Testing. When a test fails, your agent sees this, and the text file lists what was on the screen:

```
FAILED DemoUITests/BrowseUITests/testBooksLoad (0.3 s)
  ~/app/UITests/BooksUITests.swift:9: failed - on purpose
  on the screen then: ~/app/.ios-slim/runs/20261229-011159-56119/failures/BrowseUITests.testBooksLoad.txt (and .png)

3 passed, 1 failed, 0 skipped in 14 s on 1 simulator (10 s of tests)
only those again: ios-slim test --failed
RESULT: failed
```

The last line is `RESULT: passed` only if no test you asked for failed or went missing.

## How it gets faster

- **Tests wait for changes, not for time.** XCTest looks once a second. ios-slim looks when the app's screen has changed.
- **The app starts over instead of being launched** for each test, if you give it [one file](docs/fast-tests.md#start-over-instead-of-launching-the-app).
- **Several simulators share the test classes**, as many as the Mac has room for.
- **Up to 90 iOS services that tests don't need are off** in the simulators.
- **Agents take turns.** Whoever has used the simulators least goes first, and a killed run gives its simulator back.

[How it works](docs/how-it-works.md) has every technique with what it gained, and why a pass can be believed.

## When to use something else

| You have | Use |
|---|---|
| One long suite, one person, enough memory | `xcodebuild -parallel-testing-enabled YES`: nothing to install, try it first |
| Agents that only need a simulator each, or several Macs, or Android | [Simlock](https://github.com/callstackincubator/simlock) |
| Too little memory, and your own way of running tests | [simslim](https://github.com/MobAI-App/simslim) |
| One suite over several Macs you own | [Marathon](https://github.com/MarathonLabs/marathon) or [Mendoza](https://github.com/Subito-it/Mendoza) |
| Code coverage, the `.xcresult`, or tests on a real device | `xcodebuild test`: ios-slim gives you none of them |

## What it does to your Mac

- **Loads two libraries** into the app and the test runner while tests run. They replace private methods of XCTest and UIKit, so a new Xcode
  can break a part. That part is then left out and named. What you build and ship doesn't contain them.
- **Makes simulators** called `ios-slim 1`, `ios-slim 2` and so on, and leaves yours alone. They shut down half an hour after the last run.
- **Tells your agents,** in every project on this Mac, so that they share the simulators. `install` copies a
  [skill](skills/ios-simulator-tests/SKILL.md) to `~/.agents/skills` and `~/.claude/skills`, and links the command into `~/.local/bin`.
- **Writes** to `.ios-slim/` in your project (ignored by git), `~/.cache/ios-slim` and `/tmp`.
- **Keeps the Mac awake** while tests run, and stops a test run if memory gets very short or the screen stops answering.

`ios-slim uninstall` removes the simulators, the skill, the command and its files, and says what is left.

## More

[Troubleshooting](docs/troubleshooting.md) · [Writing fast UI tests](docs/fast-tests.md) · [What didn't work](docs/lessons.md) ·
[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

MIT. Turning services off before the boot, and part of the list, come from [simslim](https://github.com/MobAI-App/simslim): [credits](CREDITS.md).
