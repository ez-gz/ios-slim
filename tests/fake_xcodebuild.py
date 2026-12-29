"""Launch the CLI with a fake xcodebuild. Each wait delivers the next batch of log lines."""
import json, os, plistlib, time
from pathlib import Path

from ios_slim import backend, build as builder, child, cli, config, lane, queue, report, runner, xctestrun

home = Path(os.environ["IOS_SLIM_HOME"])
mode = os.environ["SCENARIO"]


def value(args, flag):
    return args[args.index(flag) + 1]


def build(args, log):
    if os.environ.get("BUILD_ERROR"):
        print(os.environ["BUILD_ERROR"], file=log)
        return 65
    if "BROKEN=1" in args:
        print("/Sample.swift:3: error: no such thing", file=log)
        print("error: " + "no Info.plist " * 30 + "(in target 'Unit' from project 'Sample')", file=log)
    products = Path(value(args, "-derivedDataPath")) / "Build/Products"
    products.mkdir(parents=True, exist_ok=True)
    if mode == "no-tests":
        return 0
    target = {"EnvironmentVariables": {"USER_SETTING": "keep"},
              "TestingEnvironmentVariables": {"DYLD_INSERT_LIBRARIES": "/existing"},
              "UITargetAppEnvironmentVariables": {}, "SystemAttachmentLifetime": "keepAlways"}
    data = {"UI": dict(target, IsUITestBundle=True), "Unit": target}
    if mode == "no-ui":
        del data["UI"]
    if mode == "collision":
        data["Other"] = dict(target, TestBundlePath="__TESTROOT__/Other/Unit.xctest")
    if mode == "disabled":
        data = {"TestConfigurations": [{"Name": "Off", "IsEnabled": False, "TestTargets": []}]}
    swift_targets = []
    if mode in ("swiftui", "quiet", "both", "empty-swift"):
        swift_targets.append("UI")
    if mode in ("both", "mixed", "unshared", "unshared-fail", "unshared-error", "unshared-cut",
                "absent", "namesakes", "empty-swift", "same-short", "swift", "old-swift", "late-result", "nested", "german-mixed"):
        swift_targets.append("Unit")
    for swift in swift_targets:
        bundle = products / (swift + ".xctest")
        bundle.mkdir(exist_ok=True)
        (bundle / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": swift}))
        header = b"@rpath/Testing.framework/Testing\0" if mode == "old-swift" else b"\xcf\xfa__DATA_CONST\0__swift5_tests\0"
        (bundle / swift).write_bytes(header)
        data[swift] = dict(data[swift], TestBundlePath=f"__TESTROOT__/{swift}.xctest")
    if mode == "renamed":
        data["UI"] = dict(data["UI"], TestBundlePath="__TESTROOT__/Renamed.xctest")
    if mode == "configurations" or mode.startswith("german"):
        configurations = []
        for name in ("English", "German"):
            targets = [dict(t, BlueprintName=n) for n, t in data.items()]
            configurations.append({"Name": name, "TestTargets": targets})
        data = {"TestConfigurations": configurations}
        german = data["TestConfigurations"][1]
        if mode == "german-skips":
            german["TestTargets"][0]["SkipTestIdentifiers"] = ["Alpha/testTwo()"]
        german["IsEnabled"] = mode != "german-off"
    if mode == "slow-build":
        sleep(.5)
    plans = {"plans": ["Fast", "Full"], "named-plans": ["Daily Tests", "Full"]}
    for plan in plans.get(mode, ["Fast"]):
        run = data
        if mode == "named-plans":
            targets = [dict(t, BlueprintName=n) for n, t in data.items()]
            run = dict(TestPlan=dict(Name=plan), TestConfigurations=[dict(TestTargets=targets)])
        (products / (plan.replace(" ", "_") + "_iphonesimulator.xctestrun")).write_bytes(plistlib.dumps(run))
    with (home / "builds").open("a") as f:
        print("built", file=f)
    return 65 if "BROKEN=1" in args else 0


def take(folder, name, worker, say):
    if mode == "long-name":   # no file can have it, so the runner runs it all the same
        return True
    path = folder / "taken" / name.replace("/", ".")
    if not path.exists():
        for request in folder.glob("yield-*"):
            try:
                request.unlink()
            except FileNotFoundError:
                continue
            say("ios-slim: gave way")
            return False
    try:
        with path.open("x") as f:
            f.write(worker)
    except FileExistsError:
        return path.read_text() == worker
    return True


def wait_for_file(path):
    deadline = time.monotonic() + 5
    while not path.exists():
        if time.monotonic() > deadline:
            raise TimeoutError(path)
        time.sleep(.01)


def run(args, log):
    def say(*words):
        print(*words, file=log, flush=True)

    data = plistlib.loads(Path(value(args, "-xctestrun")).read_bytes())
    env = dict(xctestrun.targets(data)).get("UI", {}).get("EnvironmentVariables", {})
    folder = Path(env["IOS_SLIM_QUEUE"]) if "IOS_SLIM_QUEUE" in env else None
    worker = env.get("IOS_SLIM_WORKER")
    only = [a.split(":", 1)[1] for a in args if a.startswith("-only-testing:")]
    skip = [a.split(":", 1)[1] for a in args if a.startswith("-skip-testing:")]
    rounds = int(value(args, "-test-iterations")) if "-test-iterations" in args else 1
    with (home / "calls").open("a") as f:
        print(json.dumps(dict(only=only, skip=skip, data=data, device=value(args, "-destination"), args=args)), file=f)
    if mode == "deployment":
        say("error: The deployment target is higher than the simulator OS.")
        return 70
    if mode == "no-ui":
        say("Test Suite 'Unit.xctest' started.\nTest Case '-[Child testBase]' passed (0.1 seconds).\n"
            "Test Case '-[Sibling testBase]' passed (0.1 seconds).\nTest Suite 'Selected tests' passed.")
        return 0
    if mode == "silent":   # the library didn't load
        folder = None
    if folder and mode != "unshared":
        say("ios-slim: loaded into the test runner")
    if mode == "host-crash":
        say("Restarting after unexpected exit, crash, or test timeout")
    if mode in ("empty-swift", "same-short"):
        say("Test Suite 'Selected tests' passed.")
        count = 2 if mode == "same-short" else 1
        for _ in range(count):
            say("◇ Test holds() started.\n✔ Test holds() passed after 0.1 seconds.")
        say(f"✔ Test run with {count} tests passed after 0.1 seconds.")
        if mode == "empty-swift":
            say("Test Suite 'Selected tests' passed.\n✔ Test run with 0 tests passed after 0.1 seconds.")
        return 0
    if mode == "unfit":
        with open(config.scratch("first") + "/unfit", "a") as f:   # as `slim_unfit` does
            f.write("sendEvent:\nhitPoint: (v16, not v24)\nsendEvent:\n")
    if mode == "quiet":
        say("\u25c7 Test buy() started.")
        os.utime(log.name, (1, 1))
        yield
        raise AssertionError("runner did not stop the silent test")
    if mode.startswith("unshared"):
        folder = None
        if worker == "1":
            say("Test Suite 'Selected tests' passed.")   # XCTest's, of a target that has only the other kind
            say("\u2714 Test unit() passed after 0.1 seconds.\n" * rounds + "\u2714 Test run with 1 test passed after 0.1 seconds.")
            yield
        if mode == "unshared":
            say("ios-slim: can't share classes\nios-slim: loaded into the test runner")
        elif worker == "1":
            wait_for_file(home / "second-began")
        else:   # the disk is full by now, say
            say("ios-slim: can't share classes")
            say("Test Case '-[UI.Alpha testOne]' started.")
            if mode == "unshared-error":
                say("/Sample.swift:9: error: -[UI.Alpha testOne] : wrong total")
            if mode == "unshared-fail":
                say("Test Case '-[UI.Alpha testOne]' failed (1.0 seconds).\nTest Case '-[UI.Alpha testTwo]' started.")
            (home / "second-began").touch()
            yield
            raise AssertionError("the second lane went on with everything")
    if mode == "namesakes":   # and only one of them is there
        say("Test Suite 'Selected tests' passed.\n◇ Test holds() started.\n✔ Test holds() passed after 0.1 seconds.\n"
            "✔ Test run with 1 test passed after 0.1 seconds.\n** TEST EXECUTE SUCCEEDED **")
        return 0
    if mode in ("empty", "empty-named"):   # the unit tests' target has none
        named = "Test Suite 'Unit.xctest' {}.\n" if mode == "empty-named" else ""
        say(named.format("started at 1") + named.format("passed at 1") + "Test Suite 'All tests' passed.\n"
            "\t Executed 0 tests, with 0 failures\nTest Suite 'UI.xctest' started at 2")
    if mode in ("swift", "old-swift", "late-result", "nested"):
        say("Test Suite 'Selected tests' passed.")
        if mode in ("old-swift", "nested"):
            os.utime(log.name, (1, time.time() - 6))
            yield
        say("◇ Suite Shelf started.\n◇ Test holds() started.")
        say("✔ Test holds() passed after 0.1 seconds.")
        case = lambda name, result: dict(nodeType="Test Case", name=name, nodeIdentifier="Shelf/" + name, result=result)
        cases = [case("holds()", "Passed")]
        if mode == "nested":
            cases[0]["nodeIdentifier"] = "Shelf/Inner/holds()"
        if mode == "swift":
            say("◇ Test breaks() started.\n✘ Test breaks() failed after 0.1 seconds with 1 issue.\n"
                "✘ Test run with 2 tests failed after 0.2 seconds with 1 issue.")
            cases.append(case("breaks()", "Failed"))
        else:
            say("✔ Suite Shelf passed after 0.1 seconds.\n✔ Test run with 1 test passed after 0.1 seconds.")
        if mode == "late-result":
            os.utime(log.name, (1, time.time() - 20))
            yield
        bundle = Path(value(args, "-derivedDataPath")) / "Logs/Test/one.xcresult"
        bundle.mkdir(parents=True)
        (bundle / "tests.json").write_text(json.dumps(dict(testNodes=[dict(nodeType="Unit test bundle", name="Unit", children=cases)])))
        return 0
    if mode == "german-mixed":   # the Swift test runs in English only
        for tests in (1, 0):
            say("Test Case '-[Unit.Sums testOne]' passed (0.1 seconds).\nTest Suite 'All tests' passed.\n"
                + "\u2714 Test holds() passed after 0.1 seconds.\n" * tests
                + f"\u2714 Test run with {tests} tests passed after 0.1 seconds.")
        return 0
    if mode == "unordered":
        say("ios-slim: can't change the order of tests")
    if mode == "both":
        say("Test Suite 'All tests' passed.\n\u2714 Test buy() passed after 0.1 seconds.\n"
            "\u2714 Test run with 1 test passed after 0.1 seconds.")
    if mode == "mixed" and "Unit" in only:
        say("Test Suite 'All tests' passed.\n\u2714 Test unit() passed after 0.1 seconds.\n"
            "\u2714 Test run with 1 test passed after 0.1 seconds.")
    classes = {"UI/Alpha": ["testOne", "testTwo"]}
    if mode == "late":   # the unit tests take a while, and only then is it said which classes there are
        classes.update({f"UI/More{i}": ["testOne"] for i in range(5)})
        if worker == "1":
            say("Test Case '-[Unit.Sums testOne]' started.\nTest Case '-[Unit.Sums testOne]' passed (0.1 seconds).")
            yield
            sleep(.3)
        else:
            (home / "second-began").touch()
    if mode == "partial":
        classes["UI/Alpha"].append("testThree")
    if mode == "many":
        classes["UI/Alpha"] = [f"test{i}" for i in range(10, 22)]
    if mode == "long-name":
        classes = {"UI/" + "A" * 260: ["testOne"]}
    if mode in ("share", "missing", "left", "stock"):
        classes.update({"UI/Beta": ["testOne"], "UI/Gamma": ["testOne"]})
    selected = {}
    for name, methods in classes.items():
        tests = [m for m in methods if name + "/" + m not in skip and
                 any(t in ("UI", name, name + "/" + m) for t in only)]
        if tests:
            if mode == "renamed":   # asked for by the target's name, in the log by the product's
                name = name.replace("UI/", "Renamed/")
            selected[name] = tests
            if folder:
                say(f"ios-slim: class {name} {len(tests)}")
    if mode.startswith("german") and mode != "german-off":
        rounds *= 2
    for i in range(1, rounds + 1):
        if mode == "rounds" and i == 2:
            (home / "inside").touch()
            while True:
                os.utime(log.name)
                yield
        for name, methods in selected.items():
            if mode == "left" and name == "UI/Beta":
                continue   # nobody takes it
            if folder and not take(folder, name, worker, say):
                continue
            if mode == "missing" and name == "UI/Beta":
                continue  # claimed, but the lane never ran it
            for method in methods:
                if mode == "printed" and method == "testTwo":
                    continue
                if mode == "partial" and method == "testThree":
                    continue
                if method == "testTwo":
                    if (mode.startswith("fewer") and i == 3) or (mode == "skips-once" and i > 1):
                        continue
                    if mode in ("german-less", "german-skips") and i > rounds / 2:
                        continue
                    if mode == "german-disabled" and i > rounds / 2 + 1:
                        continue
                case = "Test Case '-[%s %s]'" % (name.replace("/", "."), method)
                say(case, "started.")
                if mode == "skips-one":
                    yield   # recorded as running before the skip
                if mode == "printed":
                    say("Test Case '-[UI.Alpha testTwo]' passed (0.1 seconds).")
                if mode == "lost" and method == "testOne":
                    say('ios-slim: lost tap, made again: "Save" Button, lost: nothing was listening')
                if mode in ("over", "not-over") and method == "testTwo":
                    say("ios-slim: the app started over" if mode == "over" else "ios-slim: the app didn't start over (heard); launching it")
                if mode == "share" and method == "testOne" and name != "UI/Gamma":
                    (home / ("running-" + worker)).touch()
                    yield
                    wait_for_file(home / ("finish-" + worker))
                if mode == "late" and worker == "1":
                    yield
                    wait_for_file(home / "second-began")
                if mode in ("hold", "stock", "unshared", "swiftui"):
                    (home / "inside").touch()
                    wait_for_file(home / "release")
                if method == "testTwo":
                    while mode == "endless":
                        os.utime(log.name)
                        yield
                    if mode == "crash" or mode == "restart" and i == 1:
                        say("Restarting after unexpected exit\nExecuted 0 tests, with 0 failures")
                        continue
                    if mode == "wait-fails":
                        yield
                        raise OSError("asking the kernel failed")
                    if mode == "slow-idle" and not skip:
                        say("Wait for app to idle")
                        os.utime(log.name, (time.time() - 25,) * 2)
                        yield
                    if mode == "twice" or mode in ("stall", "stall-fail", "stall-skip", "asserted", "configurations") and not skip:
                        if mode == "asserted":
                            say("/Sample.swift:9: error: -[UI.Alpha testTwo] : wrong total")
                        say("Wait for app to idle")
                        os.utime(log.name, (1, 1))
                        yield
                        raise AssertionError("runner did not stop the stall")
                second_fails = mode in ("fail", "stall-fail") or mode == "repeat" and i == 2
                failed = method == "testTwo" and second_fails or mode in ("many", "endless")
                if failed:
                    say(f"/Sample.swift:9: error: -[UI.Alpha {method}] : wrong total")
                skip_second = mode in ("skips-one", "skips-once", "stall-skip") or (mode == "german-disabled" and i > rounds / 2)
                skipped = mode == "skips" or (method == "testTwo" and skip_second)
                say(case, "failed" if failed else "skipped" if skipped else "passed", f"({i}.0 seconds).")
        say("Test Suite 'All tests' passed.")
        if i < rounds:
            # A round looks like a whole run, even after the three-second quiet period.
            os.utime(log.name, (1, 1))
            yield
    if mode == "talks":   # and never ends
        while True:
            os.utime(log.name)
            yield
    if mode.startswith("asks"):   # and doesn't wait for the answer
        asked = Path(config.scratch("first")) / "host.request"
        asked.write_text("one\nload")
        while asked.exists():
            sleep(.01)
        if mode == "asks-twice":
            asked.write_text("two\nlast")
    if mode == "late-banner":   # what it says while it is being stopped
        os.utime(log.name, (1, 1))
        try:
            yield
        finally:
            say("** TEST EXECUTE FAILED **")
    if mode == "banner":
        say("** TEST EXECUTE FAILED **")
        os.utime(log.name, (1, 1))
        yield   # still there
    say("** TEST EXECUTE SUCCEEDED **")
    return 65 if mode == "exit" else 0


class Xcode:
    def __init__(self, command, stdout):
        self.log = open(stdout.name, "a")
        self.steps = run(command, self.log)
        self.code = None
        self.advance()

    def advance(self):
        try:
            next(self.steps)
        except StopIteration as done:
            self.code = done.value
            self.log.close()

    def poll(self):
        return self.code

    def terminate(self):
        if mode == "wait-fails":
            lent = any(lane["job"] for lane in json.loads((home / "state.json").read_text())["lanes"].values())
            (home / "terminated").write_text("still lent" if lent else "somebody else's")
        self.code = -15
        try:
            self.steps.close()
        except ValueError:   # its lane's thread is in the middle of a step
            return
        self.log.close()

    def wait(self):
        assert self.code is not None
        return self.code


real_run, real_start = child.run, child.start


def command(args, **kw):
    if args[:2] == ["xcodebuild", "build-for-testing"]:
        return build(args, kw["stdout"]), None
    return real_run(args, **kw)


def libraries(say):
    (home / "libraries").touch()
    return str(home)


def boot(*_):
    if mode == "no-boot":
        raise RuntimeError("it did not boot")
    if mode == "slow-boot":
        (home / "inside").touch()
        sleep(60)


def broken_report(self, plan, lanes_used):
    raise KeyError("a mistake of ours")


def start(args, **kw):
    if args[:2] == ["xcodebuild", "test-without-building"]:
        if mode == "no-start":
            raise OSError("no more processes")
        return Xcode(args, kw["stdout"])
    return real_start(args, **kw)


if __name__ == "__main__":
    child.run, child.start = command, start
    lane.wait_for = lambda process, seconds: process.advance()
    runner.HERE = builder.INJECT = os.environ["PATH"]
    builder.libraries, lane.boot = libraries, boot
    config.QUIET = float(os.environ.get("QUIET", 60))
    queue.ROOM_FOR = float("inf")   # don't run the Mac probes
    backend.LATE = float(os.environ.get("LATE", 10))
    builder.CHECK = float(os.environ.get("CHECK", 60))
    if mode == "bug":
        report.Results.report = broken_report
    config.SCRATCH = str(home / "scratch")
    sleep = time.sleep
    time.sleep = lambda seconds: sleep(min(.01, seconds))
    cli.main()
