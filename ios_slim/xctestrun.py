"""Read the .xctestrun for runner.py and write a copy for each lane.
Never edit Xcode's original. A stock run passes through only what lane.up supplies."""
import collections, contextlib, os, plistlib

from . import build, config

# Fast waits need the taps library to let the screen settle, so disabling taps also disables fast waits.
WAITS = "changes first idle"
PARTS = {"waits": WAITS, "taps": WAITS + " still touch lost covered", "scroll": "scroll",
         "session": "session", "speed": "speed libraries start crashes", "slim": ""}


def read_targets(path):
    with open(path, "rb") as f:
        return targets(plistlib.load(f))


def targets(run):
    """[(name, settings)] of either format: one entry per target, or test plans with configurations."""
    if "TestConfigurations" not in run:
        return [(name, t) for name, t in run.items() if not name.startswith("__") and isinstance(t, dict)]
    found = []
    for conf in run["TestConfigurations"]:
        if conf.get("IsEnabled", True):
            names = set()
            for target in conf["TestTargets"]:
                name = target.get("BlueprintName", "?")
                if name in names:
                    raise SystemExit(f"two test targets named {name}. Put them in separate schemes or rename one in Xcode")
                names.add(name)
                found.append((name, target))
    return found


def product(name, target):
    """What the logs and the libraries call it. xcodebuild's arguments take the target's own name."""
    return os.path.basename(target.get("TestBundlePath") or name).removesuffix(".xctest")


def rename(names, item):
    """Target/Class/test with another name for the target, if it has one."""
    target, slash, rest = item.partition("/")
    return names.get(target, target) + slash + rest


def is_ui(target):
    return bool(target.get("IsUITestBundle") or target.get("UITargetAppPath"))


def has_swift_testing(target, folder):
    """Older compilers leave no section for the tests. Look for the framework they link too."""
    host = target.get("TestHostPath", "").replace("__TESTROOT__", folder)
    bundle = target.get("TestBundlePath", "").replace("__TESTHOST__", host).replace("__TESTROOT__", folder)
    try:
        with open(bundle + "/Info.plist", "rb") as f:
            name = plistlib.load(f)["CFBundleExecutable"]
        with open(f"{bundle}/{name}", "rb") as f:
            header = f.read(65536)
            return b"__swift5_tests" in header or b"/Testing.framework/Testing" in header
    except (OSError, ValueError, KeyError, plistlib.InvalidFileException):
        return False


def prepare(run, lib, settings, own, given):
    """Configure the lane copy. Skip unused screen recordings and system log streaming (60% of a core)."""
    stock = "all" in settings["without"]   # then the only change is what the project's own `lane.up` has given
    if stock and not given:
        return
    for _, target in targets(run):
        runner_env = target.setdefault("EnvironmentVariables", {})
        app_env = target.setdefault("UITargetAppEnvironmentVariables", {})
        testing_env = target.setdefault("TestingEnvironmentVariables", {})
        for env in (runner_env, app_env, testing_env):
            env.update(given)
            if not stock:
                env.setdefault("OS_ACTIVITY_MODE", "disable")
        if stock:
            continue
        target.update(PreferredScreenCaptureFormat="screenshots", SystemAttachmentLifetime="keepNever")
        if not is_ui(target):
            continue
        runner_env.update(own)
        app_env.update({k: own[k] for k in ("IOS_SLIM_WITHOUT", "IOS_SLIM_ANIMATIONS")})
        if lib:
            for env, name in ((app_env, "app"), (testing_env, "runner")):
                had = env.get("DYLD_INSERT_LIBRARIES")
                env["DYLD_INSERT_LIBRARIES"] = f"{lib}/libios-slim-{name}.dylib" + (":" + had if had else "")


class Plan:
    """One selection shared by every lane. Logs use product names, command arguments use target names."""

    def __init__(self, path, targets, settings, args, lib, folder):
        self.path, self.settings, self.args, self.lib = path, settings, args, lib
        self.class_dir = folder + "/classes"
        os.makedirs(self.class_dir + "/taken")
        os.makedirs(self.class_dir + "/tests")
        self.failures = folder + "/failures"
        if not targets:
            raise SystemExit("no enabled test targets. Enable a configuration with tests in the test plan or choose another with --plan")
        products = {name: product(name, t) for name, t in targets}
        self.target_names = {bundle: name for name, bundle in products.items()}
        if len(self.target_names) != len(products):
            counts = collections.Counter(products.values())
            names = sorted(n for n, bundle in products.items() if counts[bundle] > 1)
            raise SystemExit(f"the log can't tell {', '.join(names)} apart. Give the test targets different product names in Xcode")
        self.every = [(products[name], t) for name, t in targets]
        if not args.failed:   # those come from a log
            args.tests = [rename(products, item) for item in args.tests]
        settings["skip"] = [rename(products, item) for item in settings["skip"]]
        known, self.configurations = dict(self.every), collections.Counter(name for name, _ in self.every)
        # A test claimed in one round must still run in the next.
        self.shares_tests = settings["share"] == "tests" and not args.repeat and max(self.configurations.values()) == 1
        self.ui, self.unit = [], []
        for item in args.tests or [name for name in known if name not in settings["skip"]]:
            name = item.split("/")[0]
            if name not in known:
                raise SystemExit(f"no test target {name} in scheme {settings['scheme']}, which has {', '.join(known) or 'none'}. "
                                 "Name tests as Target, Target/Class or Target/Class/test. Another scheme: `\"scheme\"` in .ios-slim.json")
            (self.ui if is_ui(known[name]) else self.unit).append(item)
        if not self.ui + self.unit:   # xcodebuild takes no name at all for every test
            raise SystemExit(f"nothing to run: `skip` leaves out every test target. Name one: {', '.join(known)}")
        self.ui_targets = {item.split("/")[0] for item in self.ui}
        self.swift = {name for name, t in self.every if has_swift_testing(t, os.path.dirname(path))}
        # Swift Testing bypasses XCTest's suites, where the runner library shares classes.
        unshared = sorted({item.split("/")[0] for item in self.ui if self.may_be_swift(item)})
        self.single_lane = not lib or "all" in settings["without"] or bool(unshared)
        self.notice = None
        if unshared and lib and "all" not in settings["without"]:
            self.notice = (f"one simulator for all of it: {', '.join(unshared)} has UI tests written with Swift Testing, "
                           "which can't be shared out")

    def may_be_swift(self, item):
        """A nested suite like Target/Outer/Inner looks just like an XCTest method."""
        return item.split("/")[0] in self.swift

    def rounds(self, test, skips):
        """Count configurations that select this test. Tags are unknowable; Swift Testing doesn't repeat a skip."""
        target, _, name = test.replace("()", "").partition("/")
        def listed(identifiers):
            return any((name + "/").startswith(i.replace("()", "") + "/") for i in identifiers)
        count = 0
        for bundle, settings in self.every:
            if bundle != target or listed(settings.get("SkipTestIdentifiers", ())):
                continue
            only = settings.get("OnlyTestIdentifiers")
            if only and not listed(only):
                continue
            if not any(key.endswith("Tags") for key in settings):
                count += 1
        return max(1, count) * (1 if skips else self.args.repeat or 1)

    def bundle_count(self, items):
        bundles = {item.split("/")[0] for item in items}
        return sum(self.configurations[name] for name in bundles)

    def lane_copy(self, worker, udid, given):
        """The path of this lane's copy, with its settings."""
        with contextlib.suppress(FileNotFoundError):
            os.remove(config.scratch(udid) + "/unfit")
        with open(self.path, "rb") as f:
            run = plistlib.load(f)
        without = {name for part in self.settings["without"] for name in PARTS.get(part, "").split()}
        if not build.speed_check_result(self.lib, udid):
            without.add("speed")
        own = {"IOS_SLIM_QUEUE": self.class_dir, "IOS_SLIM_WORKER": str(worker), "IOS_SLIM_FAILURES": self.failures,
               "IOS_SLIM_WITHOUT": ",".join(sorted(without)), "IOS_SLIM_ANIMATIONS": self.settings["animations"],
               "IOS_SLIM_SHARE": "tests" if self.shares_tests else "classes", "IOS_SLIM_BACKWARDS": "1" if self.args.backwards else "0",
               "IOS_SLIM_COSTS": "1" if self.args.costs else "0", "IOS_SLIM_CHANGES": os.environ.get("IOS_SLIM_CHANGES", "")}
        prepare(run, self.lib, self.settings, own, given)
        # Beside the first: its paths are relative to where it is.
        mine = f"{os.path.dirname(self.path)}/ios-slim-{os.getpid()}-{worker}.xctestrun"
        with open(mine, "wb") as f:
            plistlib.dump(run, f)
        return mine
