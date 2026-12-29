"""ios-slim test: builds if something changed, then runs the tests on as many simulators as the Mac has room for.

Every lane gets every UI test class and takes the next one whenever it is free, the slowest first by last time's durations. If
the project says so, one with no class left helps with those still going (inject/runner/Suites.swift). Unit tests, seconds in all, go to the first lane.
"""
import argparse, concurrent.futures, contextlib, fcntl, fnmatch, functools, glob, hashlib, json, os, plistlib, re, select, shutil, signal, subprocess, sys, tempfile, threading, time, traceback, uuid
from xml.etree import ElementTree

from . import child, config, queue, slim, xclog

HERE = os.path.dirname(os.path.abspath(__file__))
INJECT = os.path.join(os.path.dirname(HERE), "inject")
SETUP = 600   # seconds that `lane.up` may take
SLOW = 20     # a test over this many seconds is named at the end
CHECK = 300   # seconds that the check of the speed library may take: ~40 is usual
QUIET = 60    # seconds without a word after which it says how far it is: a caller may take silence for a hang
MAKES = re.compile(r"(.*/)?(project\.yml|Podfile(\.lock)?|(Project|Workspace|Tuist)\.swift|Tuist/.*)")   # `prepare` runs again when one changed
# What `--without` can leave out, and what the libraries call it. After a fast wait it is the taps' part that lets the screen
# settle before the next tap, so without that the waits are XCTest's too.
WAITS = "changes first idle"
PARTS = {"waits": WAITS, "taps": WAITS + " still touch lost covered", "scroll": "scroll", "session": "session", "speed": "speed libraries start", "slim": ""}


class BuildFailed(Exception):
    pass


def shell(command, **kw):
    """Its exit code."""
    return child.run(["/bin/bash", "-c", command], **kw)[0]


def near(path):
    """As short as it can be written from here."""
    return os.path.relpath(path)


@contextlib.contextmanager
def minutes(what, say):
    """Says each minute that it is still going: a caller may take silence for a hang."""
    start, over = time.time(), threading.Event()

    def tell():
        while not over.wait(QUIET):
            say(f"{what}: {queue.ago(time.time() - start)} so far")
    teller = threading.Thread(target=tell, daemon=True)
    teller.start()
    try:
        yield
    finally:
        over.set()
        teller.join()


# --- Building -------------------------------------------------------------------------------------------------------------

def files(root, ignore):
    """What a build may read, as seen from `root`: the whole git repository's files, because the code may be beside the project
    ("../../packages/..."). Walk the project too if git ignores it."""
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z", ":/"], cwd=root, capture_output=True, text=True)
    names = [] if out.returncode else out.stdout.split("\0")
    if out.returncode or subprocess.run(["git", "check-ignore", "-q", "."], cwd=root, capture_output=True).returncode == 0:
        for at, dirs, found in os.walk(root):
            dirs[:] = [d for d in dirs if d not in (".git", ".ios-slim", "DerivedData", "build")]
            names += [os.path.relpath(os.path.join(at, f), root) for f in found]
    names = {n for n in names if n and "/.ios-slim" not in "/" + n}.difference(*(fnmatch.filter(names, i) for i in ignore))
    return sorted(n for n in names if os.path.lexists(os.path.join(root, n)))


def fingerprint(root, names, *more):
    seen = hashlib.sha256(repr(more).encode())
    for name in names:
        try:
            s = os.stat(os.path.join(root, name))
            seen.update(f"{name}\0{s.st_mtime_ns}\0{s.st_size}\n".encode())
        except OSError:
            pass
    return seen.hexdigest()


@functools.lru_cache(None)
def xcode_version():
    return subprocess.run(["xcodebuild", "-version"], capture_output=True, text=True).stdout


def look_for_runtime():
    """Without an iOS to test on, a build is minutes for nothing."""
    c = config.mac()
    if not c["devices"]:
        listed = subprocess.run(["xcrun", "simctl", "list", "-j"], capture_output=True, text=True, check=True).stdout
        device, able = queue.kind_of_simulator(json.loads(listed), c["device"])
        if not able:
            raise SystemExit(f'no iOS simulator runtime here has an {device}. `xcodebuild -downloadPlatform iOS` gets one, or set "device" in {config.HOME}/config.json')


def libraries(say):
    """The two libraries for this Xcode, built the first time."""
    names = sorted(os.path.join(at, f) for at, _, found in os.walk(INJECT) for f in found if f.endswith((".swift", ".c", ".m", ".sh")))
    seen = hashlib.sha256(xcode_version().encode())
    for name in names:
        with open(name, "rb") as f:
            seen.update(f.read())
    folder = os.path.join(config.HOME, "lib", seen.hexdigest()[:16])
    if not os.path.exists(folder + "/libios-slim-runner.dylib"):
        start, building = time.time(), folder + f".{os.getpid()}"
        with minutes("building ios-slim's libraries", say):
            code, out = child.run([INJECT + "/build.sh", building], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if code:
            say("the libraries that make tests faster don't build with this Xcode; going on without them:\n  "
                + "\n  ".join(xclog.build_errors(out)[:5] or out.splitlines()[-5:]))
            shutil.rmtree(building, ignore_errors=True)
            return None
        try:
            os.rename(building, folder)
        except OSError:   # another run was first
            shutil.rmtree(building, ignore_errors=True)
        say(f"libraries: built for this Xcode in {time.time() - start:.0f} s")
    return folder


def build(root, c, work, say):
    """Path of the .xctestrun, built again only if something changed."""
    derived, stamp = work + "/build", work + "/built.json"
    names = files(root, c["ignore"])
    try:
        with open(stamp) as f:
            last = json.load(f)
    except (OSError, ValueError):
        last = {}
    makes = fingerprint(root, filter(MAKES.fullmatch, names), c["prepare"])
    gone = "project" in last and not os.path.exists(os.path.join(root, last["project"]))   # git needn't know of one that is made
    if c["prepare"] and (gone or (last.get("names"), last.get("makes")) != (names, makes)):
        with open(work + "/prepare.log", "w+", errors="replace") as log:
            with minutes("prepare", say):
                failed = shell(c["prepare"], cwd=root, stdout=log, stderr=log)
            if failed:
                log.seek(0)
                say("\n".join(log.read().splitlines()[-15:]))
                raise SystemExit(f"`{c['prepare']}` failed. All of it: {near(log.name)}")
        names = files(root, c["ignore"])
    which = config.find_xcode(root, c)   # in a new checkout `prepare` has only just made it
    now = fingerprint(root, names, which, c["scheme"], c["plan"], c["prepare"], c["build"], c["compileCache"], xcode_version())
    if last.get("fingerprint") == now and os.path.exists(last.get("xctestrun", "")):
        return last["xctestrun"]
    look_for_runtime()
    command = ["xcodebuild", "build-for-testing", *which, "-scheme", c["scheme"], *(["-testPlan", c["plan"]] if c["plan"] else []), "-destination", "generic/platform=iOS Simulator",
               "-derivedDataPath", derived, "ARCHS=arm64", "COMPILER_INDEX_STORE_ENABLE=NO", *c["build"]]
    if c["compileCache"] and re.search(r"\s", root):
        say("compileCache is off: Xcode can't map a folder whose name has a space in it")
    elif c["compileCache"]:
        # The checkouts' own folders are written as /^src and /^dd in what is built, so that two checkouts' files are the same.
        command += ["COMPILATION_CACHE_ENABLE_CACHING=YES", f"COMPILATION_CACHE_CAS_PATH={config.HOME}/.compiled",   # Spotlight reads ~/.cache, and leaves out a dot folder in it
                    "COMPILATION_CACHE_LIMIT_SIZE=10G", "CLANG_ENABLE_PREFIX_MAPPING=YES", "SWIFT_ENABLE_PREFIX_MAPPING=YES",
                    "CLANG_ENABLE_PROJECT_PREFIX_MAPPING=YES", "SWIFT_ENABLE_PROJECT_PREFIX_MAPPING=YES",
                    f"SWIFT_OTHER_PREFIX_MAPPINGS={derived}=/^dd", f"CLANG_OTHER_PREFIX_MAPPINGS={derived}=/^dd"]
    products = derived + "/Build/Products"
    for old in slim._list(products):
        if old.endswith(".xctestrun"):
            os.remove(os.path.join(products, old))
    with open(stamp, "w") as f:   # what is there now is about to change, also if this build fails
        json.dump({"names": names, "makes": makes, "project": which[1]}, f)
    with minutes("waiting for the build turn", say):
        turn = queue.take_turn("build", say=say)   # two compiles at once take longer than one after the other, and stall the Mac
    start = time.time()
    say(f"building: {near(work)}/build.log has the output")
    try:
        with open(work + "/build.log", "w") as log, minutes("building", say):
            code, _ = child.run(command, cwd=root, stdout=log, stderr=subprocess.STDOUT)
    finally:
        turn.close()
    made = [os.path.join(products, n) for n in slim._list(products) if n.endswith(".xctestrun")]
    if code:
        with open(work + "/build.log", errors="replace") as f:
            text = f.read()
        for line in xclog.build_errors(text)[:20] or text.splitlines()[-15:]:
            print(line.replace("/^src", root)[:300])
        raise BuildFailed(f"(build, {time.time() - start:.0f} s). All of it: {near(work)}/build.log")
    if not made:
        others = []
        with contextlib.suppress(SystemExit):
            others = [s for s in config.schemes(root, which) if s != c["scheme"]]
        raise SystemExit(f'the scheme "{c["scheme"]}" has no tests to run; add a test target to its Test action, or name another scheme '
                         f'in {config.FILE}: {{"scheme": "NAME"}}' + (f'. The others are {", ".join(others[:20])}' if others else ""))
    made.sort(key=os.path.getmtime)
    if len(made) > 1:
        plans = sorted(os.path.basename(m).split("_iphonesimulator")[0].replace(c["scheme"] + "_", "", 1) for m in made)
        raise SystemExit(f'the scheme has {len(made)} test plans ({", ".join(plans)}). Say which: --plan NAME, or "plan": "NAME" in {config.FILE}')
    with open(stamp, "w") as f:
        json.dump({"names": names, "makes": makes, "project": which[1], "fingerprint": now, "xctestrun": made[-1]}, f)
    say(f"build: {time.time() - start:.0f} s")
    return made[-1]


# --- The .xctestrun file --------------------------------------------------------------------------------------------------

def targets(run):
    """[(name, settings)] of either format: one entry per target, or test plans with configurations."""
    if "TestConfigurations" in run:
        return [(t.get("BlueprintName", "?"), t) for conf in run["TestConfigurations"] for t in conf["TestTargets"]]
    return [(name, t) for name, t in run.items() if not name.startswith("__") and isinstance(t, dict)]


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


def prepare(run, lib, c, own, app_env):
    """Changes the run's settings in place. Every UI test target and its app load our library, and Xcode stops doing what
    nobody looks at: streaming the app's system log to itself (60% of a core), and filming the screen."""
    stock = "all" in c["without"]   # then the only change is what the project's own `lane.up` says
    for _, t in targets(run):
        runner, app, tests = (t.setdefault(k, {}) for k in ("EnvironmentVariables", "UITargetAppEnvironmentVariables", "TestingEnvironmentVariables"))
        for env in (runner, app, tests):
            env.update(app_env)
            if not stock:
                env.setdefault("OS_ACTIVITY_MODE", "disable")
        if stock:
            continue
        t.update(PreferredScreenCaptureFormat="screenshots", SystemAttachmentLifetime="keepNever")
        if not is_ui(t):
            continue
        runner.update(own)
        app.update({k: own[k] for k in ("IOS_SLIM_WITHOUT", "IOS_SLIM_ANIMATIONS")})
        if lib:
            for env, name in ((app, "app"), (tests, "runner")):
                had = env.get("DYLD_INSERT_LIBRARIES")
                env["DYLD_INSERT_LIBRARIES"] = f"{lib}/libios-slim-{name}.dylib" + (":" + had if had else "")


# --- Running --------------------------------------------------------------------------------------------------------------

class Run:
    def __init__(self, root, c, a, xctestrun, lib, folder, work):
        self.root, self.c, self.a, self.xctestrun, self.lib, self.folder, self.work = root, c, a, xctestrun, lib, folder, work
        self.lock = threading.Lock()
        self.joined = self.said = time.time()
        self.say_later = None
        self.begin()
        self.queue = folder + "/classes"
        os.makedirs(self.queue + "/taken")
        os.makedirs(self.queue + "/tests")
        self.shares_tests = c["share"] == "tests" and not a.repeat   # each round is the whole list again
        self.failures = folder + "/failures"
        with open(xctestrun, "rb") as f:
            every = targets(plistlib.load(f))
        products = {name: product(name, t) for name, t in every}
        self.targets = {products[name]: name for name in products}   # everything in here has the products' names
        every = [(products[name], t) for name, t in every]
        a.tests, c["skip"] = ([rename(products, item) for item in items] for items in (a.tests, c["skip"]))
        known, self.times_each = dict(every), {name: sum(n == name for n, _ in every) for name, _ in every}
        self.ui, self.unit = [], []
        for item in a.tests or [name for name in known if name not in c["skip"]]:
            name = item.split("/")[0]
            if name not in known:
                raise SystemExit(f"no test target {name} (there {'is' if len(known) == 1 else 'are'} {', '.join(known)}). "
                                 "Name tests as Target, Target/Class or Target/Class/test")
            (self.ui if is_ui(known[name]) else self.unit).append(item)
        if not self.ui + self.unit:   # xcodebuild takes no name at all for every test
            raise SystemExit(f"nothing to run: `skip` leaves out every test target ({', '.join(known) or 'there is none'})")
        self.ui_targets = {item.split("/")[0] for item in self.ui}
        self.swift = {name for name, t in every if has_swift_testing(t, os.path.dirname(xctestrun))}   # no line of theirs names a target
        # One simulator does everything, once, if nobody shares the classes: without the library in the test runner, and for UI
        # tests written with Swift Testing, which don't go through XCTest's suites.
        unshared = sorted({item.split("/")[0] for item in self.ui if self.may_be_swift(item)})
        self.alone = not lib or "all" in c["without"] or bool(unshared)
        if unshared and lib and "all" not in c["without"]:
            self.say_later = f"one simulator for all of it: {', '.join(unshared)} has UI tests written with Swift Testing, which can't be shared out"
        self.times_file = os.path.join(config.HOME, "times", project_key(root) + ".json")
        try:
            with open(self.times_file) as f:
                self.times = json.load(f)
        except (OSError, ValueError):
            self.times = {}
        asked = set()
        for item in self.ui:
            parts = item.split("/")
            asked |= {"/".join(parts[:2])} if len(parts) > 1 else {k for k in self.times if k.startswith(parts[0] + "/")}
        self.order = sorted(asked, key=lambda name: (-self._time(name), name))
        with open(self.queue + "/order", "w") as f:
            f.write("\n".join(self.order))
        self.logs, self.problems, self.retried, self.children = [], [], [], set()
        self.stop = self.closed = self.unit_given = False   # stop: everything; closed: no more simulators
        self.lanes_used, self.failed_lanes, self.guard = 0, 0, None
        self.told, self.over = set(), threading.Event()
        self.unfit = set()   # what the libraries left out, because this Xcode or iOS isn't what they were written for
        self.unchecked = None   # the simulator to check the speed library in, once the report is out

    def may_be_swift(self, item):
        """Whether what was asked for can have Swift Testing's tests. One of those ends in "()", an XCTest's name can't."""
        return item.split("/")[0] in self.swift and (item.count("/") < 2 or item.endswith(")"))

    def late(self):
        return time.clock_gettime(time.CLOCK_UPTIME_RAW) - self.awake > self.c["timeout"]

    def begin(self):
        self.start, self.awake = time.time(), time.clock_gettime(time.CLOCK_UPTIME_RAW)   # the second one stops while the Mac sleeps

    def say(self, text):
        with self.lock:
            print(text, flush=True)
            self.said = time.time()

    def state(self):
        """Every test's, over all lanes: one that failed anywhere has failed."""
        merged = {}
        for log in list(self.logs):
            for name, s in list(log.state.items()):
                if merged.get(name) != "failed":
                    merged[name] = s
        return merged

    def so_far(self):
        states = list(self.state().values())
        return f"{states.count('passed')} passed, {states.count('failed')} failed, {time.time() - self.start:.0f} s"

    def pulse(self):
        while not self.over.wait(min(QUIET, 1)):
            if time.time() - self.said >= QUIET:
                self.say("running: " + self.so_far())

    # How many lanes the classes are worth

    def _time(self, name):
        return self.times.get(name, 10.0)

    def classes(self):
        """The classes that a runner has said there are."""
        return {name for log in self.logs for name in log.classes}

    def want(self):
        if not self.ui or self.alone:
            return 1
        if self.a.lanes:
            return self.a.lanes
        most, known = self.c["lanes"] or 99, self.classes().union(self.order)   # `order` may be the one class that somebody ran before
        if not self.order and any("/" not in item for item in self.ui):
            return most   # never run here: whatever there is
        single = all(item.count("/") == 2 for item in self.ui)
        cost = sum(map(self._time, known)) / (4 if single else 1)
        # Starting a lane costs ~15 s, so one for each 45 s of tests. One that can always help is worth it sooner.
        if self.shares_tests:
            return max(1, min(len(self.ui) if single else 99, most, round(cost / 25 + 0.5)))
        return max(1, min(len(known), most, round(cost / 45 + 0.5)))

    def left(self):
        """Classes that one more lane could do something in: those nobody has taken and, if tests are shared, those with four
        that nobody has started. Fewer are over before it is there. None while no runner has said which classes there are."""
        told = {name.replace("/", ".") for name in self.classes()}
        if not told:
            return None
        taken, count = set(slim._list(self.queue + "/taken")), 0
        for name in told:
            try:
                with open(f"{self.queue}/tests/{name}") as f:
                    waiting = sum(f"{name} {test}" not in taken for test in f.read().splitlines())
            except OSError:
                waiting = None if name not in taken else 0
            count += waiting != 0 if name not in taken else waiting >= 4
        return count

    def no_more_lanes(self):
        return self.stop or self.closed or self.unit_given and (not self.ui or self.alone or self.left() == 0 or any(log.unshared for log in self.logs))

    # Lanes

    def go(self):
        what = " ".join(self.a.tests) or "all tests"
        self.job = queue.join(os.getpid(), 1, what, tag=project_key(self.root), yield_dir=self.queue)
        code, busy, shared = 1, [], False
        with contextlib.suppress(OSError):
            with open(self.work + "/shares") as f:
                shared = bool(self.lib) and f.read() == self.lib
        if self.say_later:
            self.say(self.say_later)
        # No second simulator before the first has shown that the library is in its test runner, unless an earlier run has:
        # without it each would run every test.
        shares = lambda: shared or any(log.loaded for log in self.logs)
        try:
            pool = concurrent.futures.ThreadPoolExecutor(16)
            try:
                while not self.no_more_lanes():
                    knew = self.classes()
                    if busy and shares():
                        queue.want(self.job, self.want())
                    got = queue.wait(self.job, stop=self.no_more_lanes, say=self.say)
                    if not got and (knew or all(lane.done() for lane in busy)):
                        break
                    if not got:   # enough for the classes in `order`. The unit tests come first, and then the runner says if there are more
                        time.sleep(0.3)
                        continue
                    if self.no_more_lanes():
                        queue.give(self.job, got[0])
                        break
                    if not self.guard:
                        self.begin()   # waiting for a simulator is neither the tests' time nor a reason to stop them
                        self.guard = subprocess.Popen([sys.executable, "-I", HERE + "/machine.py", "--watch", str(os.getpid())])
                        threading.Thread(target=self.pulse, daemon=True).start()
                    self.lanes_used += 1
                    before = len(self.logs)
                    takes_unit, self.unit_given = not self.unit_given, True
                    busy.append(pool.submit(self.lane, self.lanes_used, *got, takes_unit))
                    # Not two app installs and first launches at once.
                    while not busy[-1].done() and not self.stop and not (shares() and any(log.state for log in self.logs[before:])):
                        time.sleep(0.5)
                queue.enough(self.job)
                for lane in busy:
                    lane.result()
            except BaseException as error:
                self.stop = True
                self.kill()
                concurrent.futures.wait(busy, 5)   # not longer: a simulator that is booting can't be called off
                if self.logs:
                    self.say("until then: " + self.so_far())
                if self.guard and self.guard.poll() == 0:   # else it lasts as long as we do
                    error.why = "; the reason is above"
                raise
            finally:
                self.over.set()
            if self.lib and any(log.loaded for log in self.logs) and not any(log.unshared for log in self.logs):
                with open(self.work + "/shares", "w") as f:
                    f.write(self.lib)
            if self.failed_lanes >= 3 and not self.state():
                raise SystemExit(self.problems[0])
            code = self.report()
            if self.unchecked:
                try:
                    self.check_speed(self.unchecked)
                except SystemExit:   # stopped, but the tests are over: their verdict stands
                    self.say("stopped; the next run checks it")
                except Exception as error:
                    self.say(f"could not check it, so it stays off; the next run tries again: {error}")
        finally:
            self.kill()
            if self.guard:
                self.guard.kill()
            queue.done(self.job, code, say=self.say)
        return code

    def kill(self):
        for one in list(self.children):
            one.terminate()

    def lane(self, number, n, udid, first):
        unit = self.unit if first else []
        env = {"IOS_SLIM_LANE": n, "SIM_UDID": udid}
        try:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                backend = pool.submit(self.lane_up, env)
                boot(udid, self.c, self.say)
                queue.ready(self.job, n)   # booted is all the next simulator waits for
                given = backend.result()
            xctestrun = self.own_xctestrun(number, udid, given)
        except (Exception, SystemExit) as error:
            self.say(f"lane {n}: did not come up: {config.explain(error) or error}")
            queue.give(self.job, n, broken=True)
            with self.lock:
                self.failed_lanes += 1
                if first:
                    self.unit_given = False   # the next lane is the first, then
                if self.failed_lanes == 3:
                    self.stop = True
                    self.problems.insert(0, 'three simulators did not come up: fix what the lines above say. If it isn\'t lane.up, run "ios-slim doctor", and don\'t start again until it exits 0.')
            return
        self.say(f"lane {n}: ready at {time.time() - self.start:.0f} s")
        done = threading.Event()
        try:
            if self.c["request"]:
                threading.Thread(target=self.answer, args=(udid, {**env, **given}, done), daemon=True).start()
            log = self.tests(number, n, udid, xctestrun, unit, first)
            if first and self.lib and self.ui and not self.stop and not log.gave_way and "speed" not in self.c["without"] and self.speed_is_checked(udid) is None:
                self.unchecked = udid
            if self.ui and not log.gave_way and (self.left() is None or not log.state and not unit and self.left() != 0):
                self.closed = True   # went past every class and could run none, or nobody says which there are: nor can the next one
        except Exception as error:
            self.problems.append(f"lane {n}: {type(error).__name__}: {error}")
            self.closed = True   # the run has failed, and the next lane may meet the same, for ever
        finally:
            done.set()
            if self.c["lane"].get("down"):   # before the lane is somebody else's, whose use of it stops this
                idle(self.root, n, udid, self.c["lane"])
            if self.unchecked != udid:   # else `go` still needs it; it is given back with the job
                queue.give(self.job, n)

    def lane_up(self, env):
        """Runs the project's `lane.up`. What it writes to $IOS_SLIM_ENV goes to the app and the tests."""
        if not self.c["lane"].get("up"):
            return {}
        path = f"{self.folder}/lane-{env['IOS_SLIM_LANE']}.env"
        open(path, "w").close()
        if self.c["lane"].get("down"):
            use(self.root, env["IOS_SLIM_LANE"])
        with open(path + ".log", "w+", errors="replace") as log:
            try:
                code = shell(self.c["lane"]["up"], timeout=SETUP, cwd=self.root, env={**os.environ, **env, "IOS_SLIM_ENV": path}, stdout=log, stderr=log)
                why = f"exit code {code}"
            except RuntimeError as error:   # out of time
                code, why = 1, error
            if code:
                log.seek(0)
                raise RuntimeError(f"lane.up failed ({why}): {log.read().strip()[-300:]}\nAll of it: {near(log.name)}")
        with open(path) as f:
            return dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)

    def answer(self, udid, env, done):
        """Runs the project's `request` command for what a test asks of the Mac (kit/SlimHost.swift)."""
        folder = config.scratch(udid)
        asked, answered = folder + "/host.request", folder + "/host.ack"
        with contextlib.suppress(FileNotFoundError):
            os.remove(asked)   # of a run that was stopped
        while not done.wait(0.05):
            if not os.path.exists(asked):
                continue
            with open(asked) as f:
                nonce, _, words = f.read().partition("\n")
            os.remove(asked)
            with tempfile.TemporaryFile("w+") as errors:
                code, out = child.run(["/bin/bash", "-c", self.c["request"] + ' "$@"', "request", *words.split("\n")], cwd=self.root,
                                      env={**os.environ, **env}, stdout=subprocess.PIPE, stderr=errors, text=True)
                errors.seek(0)
                if code:
                    self.problems.append(f"request {' '.join(words.split())} failed: {(errors.read() or out).strip()[-200:]}")
            with open(answered + ".new", "w") as f:
                f.write(f"{nonce}\n{'failed' if code else 'ok'}\n{out}")
            os.replace(answered + ".new", answered)

    def speed_is_checked(self, udid):
        """The speed library answers a question of the Swift runtime's in its place. It is used only with an iOS where it has
        been seen to give the runtime's own answers (inject/speed/check.swift): a new one is checked at the first run's end,
        after the report, so that a caller who doesn't wait for it loses nothing."""
        with contextlib.suppress(OSError, ValueError, TypeError):
            with open(self.lib + "/checked.json") as f:
                return json.load(f).get(runtime(udid))

    def check_speed(self, udid):
        ios = runtime(udid)
        self.say(f"checking the speed library with {ios}, once, ~40 s; the next run uses it")
        try:
            code, out = child.run([INJECT + "/speed/check.sh"], timeout=CHECK, env={**os.environ, "SIM_UDID": udid}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        except RuntimeError as error:   # as bad as a wrong answer: the next run would wait for it again
            code, out = 1, str(error)
        if code == 3:
            raise RuntimeError(out.strip()[-300:])
        path, known = self.lib + "/checked.json", {}
        with contextlib.suppress(OSError, ValueError):
            with open(path) as f:
                known = json.load(f)
        with open(path + ".new", "w") as f:
            json.dump({**known, ios: code == 0}, f)
        os.replace(path + ".new", path)
        if code:
            self.say(f"it failed with {ios} and stays off, until you delete {path}: {out.strip()[-300:]}")

    # One lane's tests

    def own_xctestrun(self, number, udid, given):
        """The path of this lane's copy, with its settings."""
        with contextlib.suppress(FileNotFoundError):
            os.remove(config.scratch(udid) + "/unfit")
        with open(self.xctestrun, "rb") as f:
            run = plistlib.load(f)
        without = {name for part in self.c["without"] for name in PARTS.get(part, "").split()} | (set() if self.speed_is_checked(udid) else {"speed"})
        own = {"IOS_SLIM_QUEUE": self.queue, "IOS_SLIM_WORKER": str(number), "IOS_SLIM_FAILURES": self.failures,
               "IOS_SLIM_WITHOUT": ",".join(sorted(without)), "IOS_SLIM_ANIMATIONS": self.c["animations"],
               "IOS_SLIM_SHARE": "tests" if self.shares_tests else "classes", "IOS_SLIM_BACKWARDS": "1" if self.a.backwards else "0",
               "IOS_SLIM_COSTS": "1" if self.a.costs else "0", "IOS_SLIM_CHANGES": os.environ.get("IOS_SLIM_CHANGES", "")}
        prepare(run, self.lib, self.c, own, given)
        # Beside the first: its paths are relative to where it is.
        mine = f"{os.path.dirname(self.xctestrun)}/ios-slim-{os.getpid()}-{number}.xctestrun"
        with open(mine, "wb") as f:
            plistlib.dump(run, f)
        return mine

    def tests(self, number, n, udid, xctestrun, unit, first):
        """Runs them, and starts again after a stall without those that are through."""
        chosen, seen_stalls = unit + self.ui, []
        # Not with --repeat: the other tests would miss rounds. Nor with several configurations: what passed in the first
        # would be left out in the others too.
        no_retry = bool(self.a.repeat) or max(self.times_each.values()) > 1
        skip = [s for s in self.c["skip"] if not any(t == s or t.startswith(s + "/") for t in self.a.tests)]
        everything = xclog.Log()
        self.logs.append(everything)
        try:
            while not self.stop:
                log, why, detail = self.once(number, n, udid, xctestrun, chosen, skip, everything, first)
                everything.cut()
                if why == "unshared":   # the first lane runs everything. What failed here already did fail
                    everything.state = {t: "failed" for t, s in everything.state.items() if s == "failed" or everything.errors.get(t)}
                if why == "crashed":
                    self.problems.append(f"the test runner crashed three times, last in {detail}")
                if why not in ("idle", "silent"):
                    break
                test = log.running() or "?"
                alone = "/" in test   # xcodebuild can leave it out next time
                picture = self.picture(udid, test)
                if picture:
                    everything.evidence.setdefault(test, picture)
                # Not again if it had failed before it stalled.
                last = test in seen_stalls or len(seen_stalls) >= 8 or not alone or no_retry or bool(everything.errors.get(test))
                self.say(f"stalled: {test} ({detail}, after {log.step or '?'}){'' if last else '; trying it once more'}." + (f" Picture: {picture}" if picture else ""))
                if last:
                    everything.state[test] = "failed"
                    everything.errors.setdefault(test, []).append(f"stalled{' twice' * (test in seen_stalls)}: {detail}, after {log.step or '?'}. A system alert over the app is the usual cause")
                    with self.lock:
                        self.retried = [t for t in self.retried if t != test]
                    skip.append(test)
                    if not alone or len(seen_stalls) >= 8 or no_retry:
                        break
                else:
                    seen_stalls.append(test)
                    with self.lock:
                        self.retried.append(test)
                    everything.state.pop(test, None)
                skip = sorted(set(skip) | set(log.finished()))
        finally:
            os.remove(xctestrun)
            with contextlib.suppress(FileNotFoundError):   # the app's output isn't in the log, so the libraries write it here (slim_unfit)
                with open(config.scratch(udid) + "/unfit", errors="replace") as f:
                    self.unfit |= set(f.read().splitlines())
        return everything

    def once(self, number, n, udid, xctestrun, chosen, skip, everything, first):
        path = f"{self.folder}/lane-{n}.log"
        command = ["xcodebuild", "test-without-building", "-xctestrun", xctestrun, "-destination", f"id={udid}",
                   "-parallel-testing-enabled", "NO", "-test-timeouts-enabled", "YES",
                   "-default-test-execution-time-allowance", str(self.c["allowance"]), "-derivedDataPath", f"{self.folder}/results-{number}"]
        xcode = re.match(r"Xcode (\d+)", xcode_version())
        if xcode and int(xcode[1]) >= 16 and "all" not in self.c["without"]:   # an older one ends at a word it doesn't know
            command += ["-collect-test-diagnostics", "never"]
        command += [f"-{how}-testing:{rename(self.targets, t)}" for how, items in (("only", chosen), ("skip", skip)) for t in items]
        if self.a.repeat:
            command += ["-test-iterations", str(self.a.repeat)]
        with open(path, "a") as out:
            begins = out.tell()
            xcode = child.start(command, cwd=self.root, stdout=out, stderr=subprocess.STDOUT)
        self.children.add(xcode)
        ends = lambda items: sum(self.times_each[t] for t in {item.split("/")[0] for item in items})
        bundles, swift = ends(chosen), ends(filter(self.may_be_swift, chosen))
        if self.a.repeat:
            bundles = float("inf")   # each round ends like a whole run: only xcodebuild's own last line counts
        log, why = xclog.Log(), None
        everything.swift_runs = []   # Swift Testing's tests all run again after a stall
        try:
            with open(path, errors="replace", newline="") as f:
                f.seek(begins)
                while True:
                    text = f.read()
                    log.read(text)
                    everything.read(text)
                    self.tell(everything)
                    # A UI test logs all the time. A unit test may say nothing for as long as it is allowed to take.
                    silence = self.c["silence"] if log.test and log.test.split("/")[0] in self.ui_targets else self.c["allowance"] + 30
                    quiet = time.time() - os.fstat(f.fileno()).st_mtime
                    why = ("unshared", "") if log.unshared and not first else xclog.why_stop(log, quiet, bundles, self.c["silence"] * 2 / 3, silence, swift=swift)
                    if why or xcode.poll() is not None or self.late():
                        break
                    wait_for(xcode, 1.0)
                if why and why[0] == "over":   # it usually ends by itself now; not cut off while it still has something to say
                    # Only the finished result bundle can confirm a Swift suite or test by name.
                    need_names = any(log.swift_runs) and any("/" in t and self.may_be_swift(t) for t in chosen)
                    while xcode.poll() is None and time.time() - os.fstat(f.fileno()).st_mtime < (60 if need_names else 3):
                        if self.late():
                            why = None
                            break
                        wait_for(xcode, 0.5)
                if not why and xcode.poll() is None:
                    self.problems.append(f"stopped after {self.c['timeout']} s (`timeout` in {config.FILE})")
                    self.stop = True
                code = xcode.poll()
                if code is None:
                    xcode.terminate()
                xcode.wait()
                text = f.read() + "\n"   # its last line may have no end
                log.read(text)
                everything.read(text)
        finally:   # the simulator may be somebody else's in a moment
            if xcode.poll() is None:
                xcode.terminate()
                xcode.wait()
            self.children.discard(xcode)
        if any(everything.swift_runs):
            self.name_swift(everything, f"{self.folder}/results-{number}")
        if (code or log.said_failed) and not log.swift_failed and "failed" not in log.state.values():
            said = [line for line in log.tail if "error" in line.lower()] or log.tail
            self.problems.append(f"xcodebuild {f'ended with {code}' if code else 'says FAILED'}, though no test failed: " + " | ".join(said[-3:])[:400])
        return (log, *(why or ("over", "")))

    def name_swift(self, log, results):
        """Gives Swift Testing's tests their whole names, from the newest result bundle."""
        try:
            path = max(glob.glob(glob.escape(results) + "/Logs/Test/*.xcresult"), key=os.path.getmtime)
            out = subprocess.run(["xcrun", "xcresulttool", "get", "test-results", "tests", "--path", path, "--compact"], capture_output=True, text=True, timeout=60)
            log.exact(json.loads(out.stdout)["testNodes"])
        except (ValueError, KeyError, OSError, subprocess.TimeoutExpired) as error:
            self.say(f"couldn't check the full Swift Testing names in the result bundle ({type(error).__name__}). Using short names from the log. Please report it at {config.ISSUES}")
        self.told |= {name for name, state in log.state.items() if name.endswith(")") and state == "failed"}   # said already, by its short name

    def tell(self, log):
        """A failure is said, and put on record for --failed, when it happens: whoever waits may want to stop here."""
        for name, state in list(log.state.items()):
            if state == "failed" and name not in self.told:
                self.told.add(name)
                self.say(f"failed: {name}" + (f"\n  {log.errors[name][0].replace('/^src', self.root)[:200]}" if log.errors.get(name) else ""))
        with self.lock:
            self.remember(self.state())

    def picture(self, udid, test):
        """What is on the screen. Its path, if there is one."""
        os.makedirs(self.failures, exist_ok=True)
        path = f"{self.failures}/stall-{file_name(test)}.png"
        slim.simctl("io", udid, "screenshot", path)
        return path if os.path.exists(path) else None

    # The verdict

    def report(self):
        """From each test's own line, never from the last "Executed N tests, with 0 failures": after a crash the runner starts
        again and prints that about nothing."""
        state, seconds, errors, evidence, costs, classes, rounds = self.state(), {}, {}, {}, {}, {}, {}
        for log in self.logs:
            for name, s in log.seconds.items():
                seconds[name] = seconds.get(name, 0) + s
            for name, more in log.rounds.items():
                rounds[name] = [a + b for a, b in zip(more, rounds.get(name, (0, 0)))]
            errors.update(log.errors)
            evidence.update(log.evidence)
            for name, count in log.classes.items():
                classes[name] = max(count, classes.get(name, 0))
            for name, (count, s) in log.costs.items():
                n, total = costs.get(name, (0, 0.0))
                costs[name] = (n + count, total + s)
        names = lambda *which: sorted(n for n, s in state.items() if s in which)
        failed, unfinished = names("failed"), names("started")
        ran = {}
        for name in state:
            ran[name.rpartition("/")[0]] = ran.get(name.rpartition("/")[0], 0) + 1
        missed = [f"{ran.get(n, 0)} of the {count} tests of {n}" for n, count in sorted(classes.items()) if ran.get(n, 0) < count]
        short = {n for n in state if "/" not in n}
        suites = {s for log in self.logs for s in log.swift_suites}

        def seen(t):
            if any(n == t or n.startswith(t + "/") for n in state):
                return True
            # Without the result bundle the log can still confirm a test or suite by its short name.
            if not short or not self.may_be_swift(t):
                return False
            return t in self.swift or t.split("/")[-1] in (short if t.endswith(")") else suites)

        never = [t for t in self.a.tests if not seen(t)]
        if missed:
            self.problems.append("not everything ran, only " + ", ".join(missed))
        gone = [t for t in self.retried if t not in state]
        if gone:
            self.problems.append("stalled, and never ran again: " + ", ".join(gone))
        fewer = [f"{n} {rounds.get(n, (0, 0))[1]}" for n in names("passed") if rounds.get(n, (0, 0))[1] < (self.a.repeat or 0)]
        if fewer:
            self.problems.append(f"ran fewer than the {self.a.repeat} rounds asked for: " + ", ".join(fewer))
        if self.lib and not any(log.loaded for log in self.logs) and any(n.split("/")[0] in self.ui_targets for n in state):
            self.unfit.add("all in the test runner (it didn't load the library)")
        still = self.remember(state, whole=not self.problems)
        if never and not missed:
            swift = any("/" in t and t.split("/")[0] in self.swift and not t.endswith(")") for t in never)
            self.problems.append("no such test, or it never ran: " + ", ".join(never) + (' (Swift Testing\'s names end in "()": Target/Suite/test())' if swift else ""))
        if self.a.backwards and (not self.ui or not self.lib or any(log.unshared or log.unordered for log in self.logs)):
            self.problems.append("nothing ran backwards: that takes UI tests written with XCTest, and ios-slim's library in the test runner")
        if not state:
            self.problems.append("no test ran" + (f"; see {self.folder}/lane-*.log" if self.logs else ""))
        elif len(names("skipped")) == len(state):
            self.problems.append(f"all {len(state)} tests were skipped, so nothing was tested")
        if any(log.swift_failed for log in self.logs) and not failed:
            self.problems.append("Swift Testing reports a failure")
        self.save_times(seconds)
        wall, bad, folder = time.time() - self.start, failed + unfinished, near(self.folder)
        ok = not bad and not self.problems
        lost = [tap for log in self.logs for tap in log.lost]
        # The files first: whoever stops us while we talk has them.
        with open(self.folder + "/result.json", "w") as f:
            json.dump({"ok": ok, "plan": self.c["plan"], "seconds": round(wall, 1), "waited": round(self.start - self.joined, 1), "lanes": self.lanes_used, "problems": self.problems, "retried": self.retried, "lost": lost, "unfit": sorted(self.unfit),
                       "tests": {n: {"state": s, "seconds": round(seconds.get(n, 0), 2), "errors": errors.get(n, []), "evidence": evidence.get(n),
                                     **(dict(zip(("failures", "rounds"), rounds.get(n, (0, 0)))) if self.a.repeat else {})}
                                 for n, s in sorted(state.items())}}, f, indent=1)
        self.junit(state, seconds, errors)
        for name in bad[:10]:
            how = "(never finished)" if name in unfinished else f"({seconds.get(name, 0):.1f} s)"
            print(f"\nFAILED {name} " + ("failed {} of {}".format(*rounds.get(name, (1, 1))) if self.a.repeat else how))
            for line in errors.get(name, [])[:5]:
                print("  " + line.replace("/^src", self.root)[:400])
            if name in evidence:
                print(f"  on the screen then: {evidence[name]}" + (" (and .png)" if evidence[name].endswith(".txt") else ""))
        if len(bad) > 10:
            print(f"\n… and {len(bad) - 10} more, all in {folder}/result.json")
        if self.a.verbose:
            print("\n" + "\n".join(f"{state[n]:8} {seconds.get(n, 0):6.1f} s  {n}" for n in sorted(state)))
        for text in dict.fromkeys(self.problems):
            print(f"\nPROBLEM {text}")
        print()
        if costs:
            total = costs.get("all", (0, 0))[1] or 1
            for name, (count, s) in sorted(costs.items(), key=lambda kv: -kv[1][1]):
                print(f"  {name:14} {count:6}  {s:7.1f} s  {100 * s / total:3.0f}%")
            if self.c["animations"] == "on" and costs.get("idle", (0, 0))[1] > total / 5:
                print("  idle is mostly the app's animations after each tap: try `--animations off`, or \"animations\": \"off\" for good")
        if self.retried:
            print(f"stalled once and passed the second time: {', '.join(self.retried)}")
        if lost:
            print("taps the app lost:" + "".join(f"\n  {name}: {what[:200]}" for name, what in lost[:10]))
        if self.unfit:
            print(f"these speedups don't fit this Xcode or iOS and were left out: {', '.join(sorted(self.unfit))}. Please report it: {config.ISSUES}")
        top = sorted(seconds.items(), key=lambda kv: -kv[1])
        slow = [f"{n.split('/')[-1]} {s:.0f} s" for n, s in top if s > SLOW][:8]
        if slow:
            print(f"slow (over {SLOW} s): {', '.join(slow)}")
        # A shut lid freezes everything, and the time turns up in one innocent test.
        slept = wall - (time.clock_gettime(time.CLOCK_UPTIME_RAW) - self.awake)
        if slept > 5:
            print(f"the Mac slept {slept:.0f} s during this run; whatever test was running got those")
        if self.start - self.joined > 5:
            print(f"waited {self.start - self.joined:.0f} s for a simulator")
        failures, ran = map(sum, zip((0, 0), *rounds.values()))
        print(f"{len(names('passed'))} passed, {len(bad)} failed, {len(names('skipped'))} skipped in {wall:.0f} s "
              f"on {self.lanes_used} simulator{'s' * (self.lanes_used != 1)} ({sum(seconds.values()):.0f} s of tests)"
              + (f"; {failures} of all {ran} rounds failed" if self.a.repeat else ""), flush=True)
        if still and not ok:
            print("only those again: ios-slim test --failed" + (f" --plan {self.a.plan}" if self.a.plan else ""), flush=True)
        return 0 if ok else 1

    def junit(self, state, seconds, errors):
        """What CI services read."""
        clean = lambda text: re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "?", text)   # XML has no place for the others
        lines = [(name, s, "\n".join(errors.get(name, []))) for name, s in sorted(state.items())]
        if self.problems:   # what is wrong with the run and no test's fault would look green
            lines.append(("ios-slim/run", "failed", "\n".join(dict.fromkeys(self.problems))))
        count = lambda *which: str(sum(s in which for _, s, _ in lines))
        suite = ElementTree.Element("testsuite", name=clean(self.c["scheme"]), tests=str(len(lines)), time=f"{sum(seconds.values()):.2f}",
                                    failures=count("failed", "started"), skipped=count("skipped"))
        for name, s, said in lines:
            group, _, short = clean(name).rpartition("/")
            test = ElementTree.SubElement(suite, "testcase", classname=group.replace("/", "."), name=short, time=f"{seconds.get(name, 0):.2f}")
            if s != "passed":
                ElementTree.SubElement(test, "skipped" if s == "skipped" else "failure", message=clean(said).split("\n")[0] or s).text = clean(said)
        ElementTree.ElementTree(suite).write(self.folder + "/junit.xml", encoding="utf-8", xml_declaration=True)

    def save_times(self, seconds):
        if self.a.repeat or any(t.count("/") == 2 for t in self.a.tests):
            return   # one test's time, kept as its whole class's, would misplace the class next time
        new = {}
        for name, s in seconds.items():
            if "/" in name:
                key = name.rsplit("/", 1)[0]
                new[key] = round(new.get(key, 0) + s, 1)
        os.makedirs(os.path.dirname(self.times_file), exist_ok=True)
        with contextlib.suppress(OSError, ValueError):   # another checkout's run may have written since
            with open(self.times_file) as f:
                self.times = json.load(f)
        with open(self.times_file + f".{os.getpid()}", "w") as f:
            json.dump({**self.times, **new}, f, indent=0, sort_keys=True)
        os.replace(self.times_file + f".{os.getpid()}", self.times_file)

    def remember(self, state, whole=False):
        """What is still failing, for --failed: a pass takes a test off the list. While the tests run, those that are running
        are on it too, because a run that is killed says nothing more. `whole`: nothing cut the run short, so what was asked
        for by name and isn't in `state` is no test any more."""
        path, named = failed_file(self.work, self.c["plan"]), self.unit + self.ui
        bad, had = {n for n, s in state.items() if s in ("failed", "started")}, read_failed(path)
        still = {t for t in had if state.get(t) not in ("passed", "skipped") and not (whole and t in named)} | {n for n in bad if "/" in n}
        if any("/" not in n for n in bad):   # Swift Testing doesn't say where a test is: its whole target runs again
            still |= {t for t in named if t.split("/")[0] in self.swift}
        if still != set(had):
            with open(path + ".new", "w") as f:
                f.write("".join(t + "\n" for t in sorted(still)))
            os.replace(path + ".new", path)
        return still


def file_name(test):
    """Letters of every alphabet stay, or two tests may get one file. The same in inject/runner/Suites.swift."""
    return re.sub(r"[^A-Za-z0-9\u0080-\U0010FFFF]+", "_", test)


def runtime(udid):
    """"iOS-27-2" of a simulator."""
    for name, devices in json.loads(slim.simctl("list", "devices", "-j").stdout)["devices"].items():
        if any(d["udid"] == udid for d in devices):
            return name.rpartition(".")[2]


def boot(udid, c, say):
    """Slim, with what this Mac's projects need left on."""
    slim.boot(udid, slim.shared_keep(c["keep"]), slim="slim" not in c["without"], say=say)


def wait_for(child, seconds):
    """Until it ends, or that long: asked of the kernel, so its end is known at once."""
    events = select.kqueue()
    try:
        events.control([select.kevent(child.pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD, select.KQ_NOTE_EXIT)], 1, seconds)
    except ProcessLookupError:
        pass
    finally:
        events.close()
    child.poll()


def project_key(root):
    """The same for every checkout of a project, so a new one knows how long its tests take."""
    out = subprocess.run(["git", "rev-parse", "--git-common-dir", "--show-prefix"], cwd=root, capture_output=True, text=True)
    common, _, prefix = out.stdout.partition("\n")
    at = os.path.realpath(os.path.join(root, common)) + "/" + prefix.strip() if out.returncode == 0 else os.path.realpath(root)
    return hashlib.sha256(at.encode()).hexdigest()[:12]


def failed_file(work, plan):
    """One for each test plan: the same test can pass in one and fail in another."""
    return work + "/failed" + (f"-{plan.replace('/', '-')}" if plan else "")


def read_failed(path):
    try:
        with open(path) as f:
            return f.read().splitlines()
    except OSError:
        return []


def last_passed(work, plan):
    """Whether the last run of this plan that came to its end did."""
    for name in sorted(slim._list(work + "/runs"), reverse=True):
        with contextlib.suppress(OSError, ValueError):
            with open(f"{work}/runs/{name}/result.json") as f:
                result = json.load(f)
            if result.get("plan") == plan:
                return result["ok"]


# --- A lane's backend, when nobody has used it for a while ----------------------------------------------------------------

def use(root, n):
    """Marks a use: a file, and what it says now. It is there until `lane.down` runs (`ios-slim uninstall` asks)."""
    path, words = f"{config.HOME}/lane-{n}-{project_key(root)}.used", f"{uuid.uuid4().hex} {root}"
    with open(path, "w") as f:
        f.write(words)
    return path, words


def idle(root, n, udid, lane):
    """Leaves a `sleep` that runs `lane.down` afterwards, unless the lane is used again before that."""
    subprocess.Popen(["/bin/sh", "-c", 'sleep "$1"; [ "$(cat "$2")" != "$3" ] || { rm "$2"; exec /bin/bash -c "$4"; }', "ios-slim",
                      str(lane.get("idle", 1800)), *use(root, n), lane["down"]],
                     cwd=root, env={**os.environ, "IOS_SLIM_LANE": n, "SIM_UDID": udid},
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


# --- The command ----------------------------------------------------------------------------------------------------------

def alone_in(work, say):
    """The lock on this folder, for as long as the caller keeps it: the next build would take the app away from under this run."""
    lock, told = open(work + "/lock", "a+"), 0
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.time() - told >= QUIET:
                told = time.time()
                lock.seek(0)
                pid, _, start = lock.read().partition(" ")
                who = f" (pid {pid}, for {queue.ago(told - float(start))})" if start else ""   # else it has only just begun
                say(f"another run in this folder is going{who}; this one starts after it. If that is your own earlier run, stop this one and wait for that.")
            time.sleep(1)
    lock.truncate(0)
    lock.write(f"{os.getpid()} {time.time()}")
    lock.flush()
    return lock


def main(arguments):
    """Every run ends here, however it ends, and only here is its last line printed."""
    def stopped(number, _):
        for again in (signal.SIGTERM, signal.SIGINT):   # a handler, because what we start would inherit SIG_IGN
            signal.signal(again, lambda *_: None)
        sys.exit(128 + number)
    for number in (signal.SIGTERM, signal.SIGINT):
        if signal.getsignal(number) != signal.SIG_IGN:   # a shell's background job
            signal.signal(number, stopped)
    try:
        code, words = test(arguments)
    except BuildFailed as error:
        code, words = 1, f"failed {error}"
    except (Exception, SystemExit) as error:
        code = error.code if isinstance(error, SystemExit) else None
        if code in (None, 0) and isinstance(error, SystemExit):   # --help
            raise
        if isinstance(code, int):
            words = f"not finished (stopped by a signal{getattr(error, 'why', '')})"
        else:
            text = config.explain(error)
            if text is None:
                traceback.print_exc(file=sys.stdout)
                text = f"a bug in ios-slim: tell the user, and use `--without all` meanwhile. {type(error).__name__}: {error}"
            elif "\n" in text.strip():
                print("ios-slim: " + text.strip())
            code, words = 2, f"not run ({text.strip().splitlines()[0]})"
    print("RESULT: " + words, flush=True)
    if threading.active_count() > 1:   # a simulator that is booting, in a run that was stopped: it would speak after that line
        os._exit(code)
    return code


def test(arguments):
    """(exit code, what the last line says)"""
    p = argparse.ArgumentParser(prog="ios-slim test", description="Builds if something changed, then runs the tests on as many simulators as this Mac has room for.",
                                epilog=f"A project's settings are in its {config.FILE}. Each is explained in\n{os.path.abspath(config.__file__)}",
                                formatter_class=argparse.RawDescriptionHelpFormatter)   # the other one breaks a long path in two
    p.add_argument("tests", nargs="*", metavar="TEST", help="Target, Target/Class or Target/Class/test; all of them without")
    p.add_argument("--failed", action="store_true", help="only what is still failing")
    p.add_argument("--lanes", type=int, help="at most this many simulators")
    p.add_argument("--repeat", type=int, help="each test this many times, to see how often one fails")
    p.add_argument("--without", default="", metavar="PARTS", help=f"leave out parts of what makes tests faster: {', '.join(PARTS)} (then every iOS service is on). `all`: the tests run as Xcode would run them, on one simulator")
    p.add_argument("--animations", choices=("on", "off"), help="off: the app shows no UIKit animations, and tests don't wait for them")
    p.add_argument("--share", choices=("classes", "tests"), help="tests: a simulator with no class left helps with one still going, from its last test")
    p.add_argument("--backwards", action="store_true", help="every UI test class from its last test: finds tests that lean on the one before them")
    p.add_argument("--plan", help="which test plan, if the scheme has several")
    p.add_argument("--costs", action="store_true", help="where the time goes, by kind of call")
    p.add_argument("--build", action="store_true", help="only build")
    p.add_argument("-v", "--verbose", action="store_true", help="name the tests that passed too")
    p.error = lambda text: sys.exit(f"{text}; `ios-slim test --help` has the options")
    a = p.parse_args(arguments)
    if a.failed and a.tests:
        p.error(f"--failed picks the tests itself; leave out {' '.join(a.tests)}")
    root, c = config.project()
    c["animations"], c["plan"] = a.animations or c["animations"], a.plan or c["plan"]
    c["share"] = a.share or c["share"]
    c["without"] = c["without"] + [w for w in a.without.split(",") if w]
    wrong = [w for w in c["without"] if w not in [*PARTS, "all"]]
    if wrong:
        p.error(f"no part called {', '.join(wrong)} to leave out; there are {', '.join(PARTS)} and all")
    if a.backwards and (a.repeat or "all" in c["without"]):
        p.error("--backwards doesn't go with --repeat or --without all")
    work = root + "/.ios-slim"
    for path in (work, work + "/runs"):
        if os.path.islink(path):
            sys.exit(f"{near(path)} is a symbolic link, and ios-slim deletes old files in there. Remove the link; a folder is made in its place")
    os.makedirs(work + "/runs", exist_ok=True)
    with open(work + "/.gitignore", "w") as f:
        f.write("*\n")
    say = lambda text: print(text, flush=True)
    held = alone_in(work, say)   # until this function returns
    if a.failed:
        a.tests = read_failed(failed_file(work, c["plan"]))
        if not a.tests:
            sys.exit(f"no failures on record here{': the last complete run passed' if last_passed(work, c['plan']) else ''}; run the classes you changed, or everything")
    subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    xctestrun = build(root, c, work, say)
    with open(xctestrun, "rb") as f:
        found = [t for _, t in targets(plistlib.load(f))]
    lib = libraries(say) if "all" not in c["without"] and any(map(is_ui, found)) else None
    if a.build:
        return 0, "built (no test was run)"
    for app in {t.get("UITargetAppPath") or t.get("TestHostPath", "") for t in found}:
        c["keep"] = sorted(set(c["keep"]) | set(slim.needs(app.replace("__TESTROOT__", os.path.dirname(xctestrun)))))
    old = sorted(n for n in slim._list(work + "/runs") if re.fullmatch(r"\d{8}-\d{6}-\d+", n))
    for name in old[:-9]:
        shutil.rmtree(os.path.join(work, "runs", name), ignore_errors=True)
    folder = f"{work}/runs/{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    os.makedirs(folder)
    say(f"run: {near(folder)} (scheme {c['scheme']}{', plan ' + c['plan'] if c['plan'] else ''})")
    try:
        code = Run(root, c, a, xctestrun, lib, folder, work).go()
        return code, "failed" if code else "passed"
    finally:
        for name in slim._list(folder):
            if name.startswith("results-"):   # nobody opens them, and one is up to 100 MB
                shutil.rmtree(f"{folder}/{name}", ignore_errors=True)
