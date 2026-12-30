"""Run and watch one lane's xcodebuild attempts for runner.py.
Never let a retry erase an earlier failure or leave a process using a returned simulator."""
import contextlib, glob, json, os, re, select, shlex, subprocess, time

from . import build, child, config, slim, xclog, xctestrun


class Lane:
    def __init__(self, run, worker, number, udid, first):
        self.plan, self.results = run.plan, run.results
        self.stop, self.children = run.stop, run.children
        self.udid, self.first = udid, first
        self.log_path = f"{self.results.folder}/lane-{number}.log"
        self.derived = f"{self.results.folder}/results-{worker}"

    def tests(self, path, unit):
        """Runs them, and starts again after a stall without those that are through."""
        self.chosen, seen_stalls = unit + self.plan.ui, []
        # Skipping a finished test would also skip later rounds or configurations.
        no_retry = bool(self.plan.args.repeat) or max(self.plan.configurations.values()) > 1
        skip = [s for s in self.plan.settings["skip"] if not xclog.seen(self.plan.args.tests, s)]
        self.history = xclog.Log()
        self.results.logs.append(self.history)
        try:
            while not self.stop.is_set():
                log, why, detail = self.attempt(path, skip)
                self.history.cut()
                if why == "unshared":   # the first lane runs everything. What failed here already did fail
                    self.history.state = {t: "failed" for t, s in self.history.state.items() if s == "failed" or self.history.errors.get(t)}
                    self.history.rounds = {t: r for t, r in self.history.rounds.items() if t in self.history.state}
                if why == "crashed":
                    self.results.problems.append(f"the test runner crashed three times, last in {detail}")
                if why not in ("idle", "silent"):
                    break
                if not self.retry_after_stall(log, detail, seen_stalls, skip, no_retry):
                    break
                skip = sorted(set(skip) | set(log.finished()))
            for test in seen_stalls:
                if self.history.state.get(test) == "skipped":
                    self.history.state[test] = "failed"
                    self.history.errors.setdefault(test, []).append("stalled and then skipped. Check the skip reason in the lane log")
        finally:
            os.remove(path)
            # The app's output isn't in the log, so the libraries write it here (slim_unfit).
            with contextlib.suppress(FileNotFoundError), open(config.scratch(self.udid) + "/unfit", errors="replace") as f:
                self.results.unfit |= set(f.read().splitlines())
        return self.history

    def retry_after_stall(self, log, detail, seen_stalls, skip, no_retry):
        """A failed test stays failed, but the lane can still run the remaining tests if Xcode can skip it."""
        test = log.running() or "?"
        picture = self.picture(test)
        if picture:
            self.history.evidence.setdefault(test, picture)
        must_stop = len(seen_stalls) >= 8 or "/" not in test or no_retry
        last = test in seen_stalls or must_stop or bool(self.history.errors.get(test))
        reason = f"{detail}, after {log.step or '?'}"
        retry = "" if last else "; trying it once more"
        self.results.say(f"stalled: {test} ({reason}){retry}." + (f" Picture: {picture}" if picture else ""))
        if last:
            self.history.state[test] = "failed"
            twice = " twice" if test in seen_stalls else ""
            self.history.errors.setdefault(test, []).append(
                f"stalled{twice}: {reason}. In a UI test the usual cause is a system alert over the app, or that it crashed at launch")
            with self.results.lock:
                self.results.retried = [t for t in self.results.retried if t != test]
            skip.append(test)
            return not must_stop
        seen_stalls.append(test)
        with self.results.lock:
            self.results.retried.append(test)
        self.history.state.pop(test, None)
        return True

    def test_command(self, path, skip):
        command = ["xcodebuild", "test-without-building", "-xctestrun", path, "-destination", f"id={self.udid}",
                   "-parallel-testing-enabled", "NO", "-test-timeouts-enabled", "YES",
                   "-default-test-execution-time-allowance", str(self.plan.settings["allowance"]), "-derivedDataPath", self.derived]
        version = re.match(r"Xcode (\d+)", build.xcode_version())
        if version and int(version[1]) >= 16 and "all" not in self.plan.settings["without"]:   # an older one ends at a word it doesn't know
            command += ["-collect-test-diagnostics", "never"]
        for how, items in (("only", self.chosen), ("skip", skip)):
            command.extend(f"-{how}-testing:{xctestrun.rename(self.plan.target_names, t)}" for t in items)
        if self.plan.args.repeat:
            command += ["-test-iterations", str(self.plan.args.repeat)]
        return command

    def attempt(self, path, skip):
        command = self.test_command(path, skip)
        with open(self.log_path, "a") as out:
            begins = out.tell()
            xcode = child.start(command, cwd=self.results.root, stdout=out, stderr=subprocess.STDOUT)
        self.children.add(xcode)
        bundles = self.plan.bundle_count(self.chosen)
        swift = self.plan.bundle_count(filter(self.plan.may_be_swift, self.chosen))
        if self.plan.args.repeat:
            bundles = float("inf")   # each round ends like a whole run: only xcodebuild's own last line counts
        log = xclog.Log()
        # After a stall every target and every Swift Testing test runs again.
        self.history.swift_runs, self.history.ends = [], [t for t in self.history.ends if t]
        try:
            with open(self.log_path, errors="replace", newline="") as f:
                f.seek(begins)
                why = self.watch(xcode, f, log, bundles, swift)
                if not why and xcode.poll() is None:
                    self.results.problems.append(f"stopped after {self.plan.settings['timeout']} s (`timeout` in {config.FILE})")
                    self.stop.set()
                code = xcode.poll()
                if code is None:
                    xcode.terminate()
                xcode.wait()
                text = f.read() + "\n"   # its last line may have no end
                log.read(text)
                self.history.read(text)
        finally:   # the simulator may be somebody else's in a moment
            if xcode.poll() is None:
                xcode.terminate()
                xcode.wait()
            self.children.discard(xcode)
        if any(self.history.swift_runs):
            # Cut off before its bundle was done, as after a failure in a stock run, where it goes on to diagnose: no news then.
            self.resolve_swift_names(expected=code is not None)
        xcode_failed = code or log.said_failed
        if xcode_failed and not log.swift_failed and "failed" not in log.state.values():
            said = [line for line in log.tail if "error" in line.lower()] or log.tail
            status = f"ended with {code}" if code else "says FAILED"
            hint = xclog.hint("\n".join(said)) or f"See {os.path.relpath(self.log_path)}"
            self.results.problems.append(f"xcodebuild {status}, though no test failed: " + " | ".join(said[-3:])[:400] + " " + hint)
        return (log, *(why or ("over", "")))

    def watch(self, xcode, f, log, bundles, swift):
        """Read both this attempt and the lane's cumulative log until xcodebuild ends or must be stopped."""
        settings = self.plan.settings
        while True:
            text = f.read()
            log.read(text)
            self.history.read(text)
            self.results.tell(self.plan, self.history)
            # A UI test logs all the time. A unit test may say nothing for as long as it is allowed to take.
            silence = settings["silence"] if log.test and log.test.split("/")[0] in self.plan.ui_targets else settings["allowance"] + 30
            quiet = time.time() - os.fstat(f.fileno()).st_mtime
            if log.unshared and not self.first:
                return "unshared", ""
            why = xclog.why_stop(log, quiet, bundles, settings["silence"] * 2 / 3, silence, swift=swift)
            if why or xcode.poll() is not None or self.timed_out():
                break
            wait_for(xcode, 1.0)
        if why and why[0] == "over":   # it usually ends by itself now; not cut off while it still has something to say
            patience = 60 if any(log.swift_runs) and self.needs_names() else 3
            while xcode.poll() is None and time.time() - os.fstat(f.fileno()).st_mtime < patience:
                if self.timed_out():
                    why = None
                    break
                wait_for(xcode, 0.5)
        return why

    def timed_out(self):
        return time.clock_gettime(time.CLOCK_UPTIME_RAW) - self.results.awake > self.plan.settings["timeout"]

    def needs_names(self):
        """Only the finished result bundle can confirm a Swift suite or test by name, and that it ran in each configuration."""
        swift = list(filter(self.plan.may_be_swift, self.chosen))
        # A short name can stand for two tests, or belong to the other target.
        if sum(self.history.swift_runs) > sum("/" not in n for n in self.history.state):
            return True
        if self.plan.args.tests and len({t.split("/")[0] for t in swift}) > 1:
            return True
        for item in swift:
            if self.plan.bundle_count([item]) > 1 or ("/" in item and not xclog.seen(self.history.state, item)):
                return True
        return False

    def resolve_swift_names(self, expected):
        """Gives Swift Testing's tests their whole names, from the newest result bundle. `expected`: say so if it can't be read."""
        needed = self.needs_names()
        try:
            path = max(glob.glob(glob.escape(self.derived) + "/Logs/Test/*.xcresult"), key=os.path.getmtime)
            command = ["xcrun", "xcresulttool", "get", "test-results", "tests", "--path", path, "--compact"]
            out = subprocess.run(command, capture_output=True, text=True, timeout=60)
            self.history.exact(json.loads(out.stdout)["testNodes"])
            if needed and any("/" not in n for n in self.history.state):
                raise ValueError("unresolved Swift Testing names")
        except (ValueError, KeyError, OSError, subprocess.TimeoutExpired) as error:
            if needed:
                targets = {t.split("/")[0] for t in self.chosen}
                again = " or ".join("ios-slim test " + shlex.quote(self.plan.target_names[t]) for t in sorted(targets))
                self.results.problems.append(
                    f"couldn't read Xcode's result bundle ({type(error).__name__}), and nothing else says in which suite "
                    "and configuration a Swift Testing test ran. "
                    f"Try one whole target: {again}. Please report it at {config.ISSUES}")
            elif expected:
                self.results.say(f"couldn't check the full Swift Testing names in the result bundle ({type(error).__name__}). "
                                 f"The result still counts, with the log's short names. Please report it at {config.ISSUES}")
        # Already announced by short name.
        self.results.announced |= {name for name, state in self.history.state.items() if name.endswith(")") and state == "failed"}

    def picture(self, test):
        """What is on the screen. Its path, if there is one."""
        os.makedirs(self.plan.failures, exist_ok=True)
        path = f"{self.plan.failures}/stall-{file_name(test)}.png"
        slim.simctl("io", self.udid, "screenshot", path)
        return path if os.path.exists(path) else None


def file_name(test):
    """Keep enough of the name to avoid collisions. Match inject/runner/Suites.swift."""
    return re.sub(r"[^A-Za-z0-9_\u0080-\U0010FFFF]+", ".", test).strip(".")


def boot(udid, settings, say):
    """Slim, with what this Mac's projects need left on."""
    slim.boot(udid, slim.shared_keep(settings["keep"]), slim="slim" not in settings["without"], say=say)


def wait_for(process, seconds):
    """Until it ends, or that long: asked of the kernel, so its end is known at once."""
    with contextlib.closing(select.kqueue()) as events, contextlib.suppress(ProcessLookupError):
        events.control([select.kevent(process.pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD, select.KQ_NOTE_EXIT)], 1, seconds)
    process.poll()
