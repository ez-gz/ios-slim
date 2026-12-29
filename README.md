# ios-slim

Runs the iOS UI tests you already have faster, and shares one Mac's simulators between all your coding agents.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/speed-dark.svg">
  <img src="docs/images/speed-light.svg" alt="Wall time of the demo app's 14 tests on one simulator: xcodebuild test 266 s, ios-slim test 37 s, with one setting and one file in the app.">
</picture>

That takes one setting and [one file in the app](kit/SlimReset.swift). With nothing changed in the project, the UI tests took 29% less time
on the same simulator. Both are from one small [demo app](examples/Demo), the only one timed with this code, on one Mac that was busy with other
work: on a quiet Mac, or with tests that wait little, expect less. [How it was measured](docs/evidence.md).

## Set it up

You need a Mac with Apple silicon and Xcode with an iOS simulator. Paste this to your coding agent, in your project:

```
Clone https://github.com/ez-gz/ios-slim to ~/ios-slim, read docs/setup.md in it, and set up ios-slim for this project.
```

It times one of your test classes with and without ios-slim, and tells you whether it is worth keeping. It asks before it changes your
app or its tests. [The guide it follows](docs/setup.md) also says how to undo everything.

Or do it yourself. There are no packages, no server and no `sudo`:

```
git clone https://github.com/ez-gz/ios-slim ~/ios-slim
~/ios-slim/bin/ios-slim install      also after a `git pull`, to update
```

So far it has run on an M1 Max and on GitHub's Macs, with Xcode 27.3 and 26.6 ([tried and not tried](docs/troubleshooting.md#tried-and-not-tried)).

## Use

```
ios-slim test                              all tests of the scheme; builds first if something changed
ios-slim test AppUITests/LoginTests        one class
ios-slim test --failed                     only what still fails
ios-slim test --without all                nearly as Xcode runs them: is ios-slim the cause of a failure?
ios-slim run -- ./my-tests.sh              lends any other tool a simulator, its id in $SIM_UDID
ios-slim                                   who has which simulator, and who waits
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
| One suite, one person, enough memory | `xcodebuild -parallel-testing-enabled YES`: try it first |
| Agents that only need a simulator each, or several Macs, or Android | [Simlock](https://github.com/callstackincubator/simlock) |
| Too little memory, and your own way of running tests | [simslim](https://github.com/MobAI-App/simslim) |
| One suite over several Macs you own | [Marathon](https://github.com/MarathonLabs/marathon) or [Mendoza](https://github.com/Subito-it/Mendoza) |
| Code coverage, or tests on a real device | `xcodebuild test`: ios-slim does neither |

## What it does to your Mac

- **Loads two libraries** into the app and the test runner while tests run. They replace private methods of XCTest and UIKit, so a new Xcode
  can break a part. That part is then left out and named. What you build and ship doesn't contain them.
- **Makes simulators** called `ios-slim 1`, `ios-slim 2` and so on, and leaves yours alone. They shut down half an hour after the last run.
- **Tells your agents.** A [skill](skills/ios-simulator-tests/SKILL.md) in your home folder has them use ios-slim in every project on this Mac.
- **Writes** to `.ios-slim/` in your project (ignored by git), `~/.cache/ios-slim` and `/tmp`.
- **Keeps the Mac awake** while tests run, and stops a test run if memory gets very short or the screen stops answering.

`ios-slim uninstall` removes the simulators, the skill, the command and its files, and says what is left.

## More

[Troubleshooting](docs/troubleshooting.md) · [Writing fast UI tests](docs/fast-tests.md) · [What didn't work](docs/lessons.md) ·
[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

MIT. Turning services off before the boot, and part of the list, come from [simslim](https://github.com/MobAI-App/simslim): [credits](CREDITS.md).
