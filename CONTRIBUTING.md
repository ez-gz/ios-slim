# Contributing

**Most wanted: times from other Macs and other apps.** Almost everything we know comes from one Mac, and one app timed with this code. "It gained
nothing here" is as useful as a good number. With ios-slim cloned to `~/ios-slim`, and the Mac otherwise quiet:

```sh
PROJECT=/path/to/app ~/ios-slim/bench/run.sh 4 MyAppUITests
```

It runs those tests 17 times on one simulator: a warm-up, then four ways, four times each, in turns. It changes nothing in your app.
Then open a "Times on my app" issue. What to paste is in the folder it names at the end.

**A problem.** Open an issue with the output of `ios-slim doctor`, the command, its last 30 lines, and whether it also happens with `--without
all,slim`. The run's folder, `.ios-slim/runs/<run>`, usually has the reason. Its logs and pictures show your app, so look through them before you
attach any.

**A change.** Read [AGENTS.md](AGENTS.md) first: it has the rules and what each file does. Try it with a queue and simulators of its own:

```sh
export IOS_SLIM_HOME=$(mktemp -d); echo '{"name": "ios-slim-dev"}' > $IOS_SLIM_HOME/config.json
/usr/bin/python3 -m unittest discover -s tests    # no simulator, about two minutes
(cd examples/Demo && ../../bin/ios-slim test)      # the demo app
bin/ios-slim uninstall                             # when you are done: deletes those simulators
```

A change that claims speed needs a measurement. One that didn't work is welcome too, in [lessons](docs/lessons.md).
