"""Coordinate ios-slim test for cli.py, from the checkout lock to the final RESULT.
Never hold a simulator during the build or give unit tests to two lanes.

Lanes take UI classes longest first. With test sharing, idle lanes help finish a class (inject/runner/Suites.swift)."""
import argparse, concurrent.futures, contextlib, fcntl, os, re, shutil, signal, subprocess, sys, threading, time, traceback

from . import backend, build, config, lane, queue, report, slim, xclog, xctestrun

HERE = os.path.dirname(os.path.abspath(__file__))


class Run:
    """Own the queue job. Lanes share a fixed Plan, live Results and the stop signal and child processes."""

    def __init__(self, plan, results):
        self.plan, self.results = plan, results
        asked = set()
        for item in plan.ui:
            parts = item.split("/")
            if len(parts) > 1:
                asked.add("/".join(parts[:2]))
            else:
                asked.update(name for name in results.times if name.startswith(parts[0] + "/"))
        self.order = sorted(asked, key=lambda name: (-self.estimate(name), name))
        with open(plan.class_dir + "/order", "w") as f:
            f.write("\n".join(self.order))
        self.stop, self.children = threading.Event(), set()
        self.closed = self.unit_given = False   # stop: everything; closed: no more simulators
        self.lanes_used, self.failed_lanes, self.guard = 0, 0, None
        self.unchecked = None   # the simulator to check the speed library in, once the report is out

    def estimate(self, name):
        return self.results.times.get(name, 10.0)

    def classes(self):
        """The classes that a runner has said there are."""
        return {name for log in self.results.logs for name in log.classes}

    def lanes_needed(self):
        """How many the classes are worth."""
        if not self.plan.ui or self.plan.single_lane:
            return 1
        if self.plan.args.lanes:
            return self.plan.args.lanes
        most = self.plan.settings["lanes"] or 99
        known = self.classes().union(self.order)   # `order` may be the one class that somebody ran before
        if not self.order and any("/" not in item for item in self.plan.ui):
            return most   # never run here: whatever there is
        single = all(item.count("/") == 2 for item in self.plan.ui)
        cost = sum(map(self.estimate, known)) / (4 if single else 1)
        # Starting a lane costs ~15 s, so one for each 45 s of tests. One that can always help is worth it sooner.
        if self.plan.shares_tests:
            return max(1, min(len(self.plan.ui) if single else 99, most, round(cost / 25 + 0.5)))
        return max(1, min(len(known), most, round(cost / 45 + 0.5)))

    def classes_left(self):
        """Count untaken classes and those with four tests left (fewer finish before help arrives). None until announced."""
        told = {name.replace("/", ".") for name in self.classes()}
        if not told:
            return None
        # A name too long for a file, or a full disk: nobody can take those, and whoever comes to them runs them.
        ran = {name.replace("/", ".") for name in xclog.merged_state(self.results.logs)}
        taken, count = set(config.list_dir(self.plan.class_dir + "/taken")), 0
        for name in told:
            waiting = int(name not in taken and not any(test.startswith(name + ".") for test in ran))
            with contextlib.suppress(OSError), open(f"{self.plan.class_dir}/tests/{name}") as f:
                waiting = sum(f"{name} {test}" not in taken and f"{name}.{test}" not in ran for test in f.read().splitlines())
            count += waiting >= (4 if name in taken else 1)
        return count

    def no_more_lanes(self):
        if self.stop.is_set() or self.closed:
            return True
        if not self.unit_given:
            return False
        if not self.plan.ui or self.plan.single_lane or self.classes_left() == 0:
            return True
        return any(log.unshared for log in self.results.logs)

    def execute(self):
        what = " ".join(self.plan.args.tests) or "all tests"
        # Who gives way does so in one configuration. In the next its new runner would take the classes that it had left.
        self.job = queue.join(os.getpid(), 1, what, tag=config.project_key(self.results.root),
                              yield_dir=self.plan.class_dir if max(self.plan.configurations.values()) == 1 else None)
        futures, shared_before = [], False
        with contextlib.suppress(OSError), open(self.results.work + "/shares") as f:
            shared_before = bool(self.plan.lib) and f.read() == self.plan.lib
        if self.plan.notice:
            self.results.say(self.plan.notice)
        try:
            pool = concurrent.futures.ThreadPoolExecutor(16)
            try:
                self.schedule(pool, futures, shared_before)
                queue.enough(self.job)
                for future in futures:
                    future.result()
            except BaseException as error:
                self.stop.set()
                self.stop_children()
                concurrent.futures.wait(futures, 5)   # not longer: a simulator that is booting can't be called off
                if self.results.logs:
                    self.results.say("until then: " + self.results.so_far())
                if self.guard and self.guard.poll() == 0:   # else it lasts as long as we do
                    error.why = "; the reason is above"
                raise
            finally:
                self.results.over.set()
            if self.plan.lib and any(log.loaded for log in self.results.logs) and not any(log.unshared for log in self.results.logs):
                with open(self.results.work + "/shares", "w") as f:
                    f.write(self.plan.lib)
            if self.failed_lanes >= 3 and not xclog.merged_state(self.results.logs):
                raise SystemExit(self.results.problems[0])
            code = self.results.report(self.plan, self.lanes_used)
            if self.unchecked:
                try:
                    build.check_speed(self.plan.lib, self.unchecked, self.results.say)
                except SystemExit:   # stopped, but the tests are over: their verdict stands
                    self.results.say("stopped; the next run checks it")
                except Exception as error:
                    self.results.say(f"could not check it, so it stays off; the next run tries again: {error}")
        finally:
            self.stop_children()
            if self.guard:
                self.guard.kill()
            if all(future.done() for future in futures):   # otherwise GRACE lets child.py stop any boot first
                queue.done(self.job, say=self.results.say)
        return code

    def stop_children(self):
        for process in list(self.children):
            process.terminate()

    def schedule(self, pool, futures, shared_before):
        def shares():   # without the runner library every lane would run every test
            return shared_before or any(log.loaded for log in self.results.logs)

        def stop():   # the simulator kept for the speed check won't come free before the report
            return self.no_more_lanes() or (bool(self.unchecked) and all(f.done() for f in futures))

        while not self.no_more_lanes():
            known_classes = self.classes()
            if futures and shares():
                queue.want(self.job, self.lanes_needed())
            granted = queue.wait(self.job, stop=stop, say=self.results.say)
            if not granted and (known_classes or all(future.done() for future in futures)):
                break
            if not granted:   # enough for the classes in `order`. The unit tests come first, and then the runner says if there are more
                time.sleep(0.3)
                continue
            if self.no_more_lanes():
                queue.give(self.job, granted[0])
                break
            if not self.guard:
                self.results.begin()   # waiting for a simulator is neither the tests' time nor a reason to stop them
                self.guard = subprocess.Popen([sys.executable, "-I", HERE + "/machine.py", "--watch", str(os.getpid())])
                threading.Thread(target=self.results.pulse, daemon=True).start()
            self.lanes_used += 1
            before = len(self.results.logs)
            first, self.unit_given = not self.unit_given, True
            futures.append(pool.submit(self.run_lane, self.lanes_used, *granted, first))
            # Not two app installs and first launches at once.
            while not futures[-1].done() and not self.stop.is_set():
                if shares() and any(log.state for log in self.results.logs[before:]):
                    break
                time.sleep(0.5)

    def run_lane(self, worker, number, udid, first):
        """`worker` counts the lanes this run was given. `number` is the lane's in the queue: one given back can come again."""
        plan, results = self.plan, self.results
        unit = plan.unit if first else []
        env = {"IOS_SLIM_LANE": number, "SIM_UDID": udid}
        try:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                hook = plan.settings["lane"]
                startup = pool.submit(backend.up, results.root, results.folder, hook, env) if hook.get("up") else None
                lane.boot(udid, plan.settings, results.say)
                queue.ready(self.job, number)   # booted is all the next simulator waits for
                given = startup.result() if startup else {}
            path = plan.lane_copy(worker, udid, given)
        except (Exception, SystemExit) as error:
            results.say(f"lane {number}: did not come up: {config.explain(error) or error}")
            queue.give(self.job, number, broken=True)
            with results.lock:
                self.failed_lanes += 1
                if first:
                    self.unit_given = False   # the next lane is the first, then
                if self.failed_lanes == 3:
                    self.stop.set()
                    results.problems.insert(0, "three simulators did not come up: fix what the lines above say. "
                                            'If it isn\'t lane.up, run "ios-slim doctor", and don\'t start again until it exits 0.')
            return
        results.say(f"lane {number}: ready at {time.time() - results.start:.0f} s")
        ended = []
        try:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:   # its end waits for a request that is still going
                request, answers = plan.settings["request"], None
                if request:
                    backend.forget(udid)
                    answers = pool.submit(backend.answer, results.root, request, udid, {**env, **given}, ended, results.problems)
                try:
                    log = lane.Lane(self, worker, number, udid, first).tests(path, unit)
                    self.finish_lane(log, first, udid, unit)
                finally:
                    ended.append(time.monotonic())
            if answers:
                answers.result()
        except Exception as error:
            results.problems.append(f"lane {number}: {type(error).__name__}: {error}")
            self.closed = True   # the run has failed, and the next lane may meet the same, for ever
        finally:
            if hook.get("down"):   # before the lane is somebody else's, whose use of it stops this
                backend.down_when_idle(results.root, number, udid, hook)
            if self.unchecked != udid:   # the speed check keeps its simulator until the job ends
                queue.give(self.job, number)

    def finish_lane(self, log, first, udid, unit):
        plan = self.plan
        if not plan.ui or log.gave_way:
            return
        can_check = first and plan.lib and not self.stop.is_set()
        if can_check and "speed" not in plan.settings["without"] and build.speed_check_result(plan.lib, udid) is None:
            self.unchecked = udid
        # No class list, or this lane couldn't take any remaining class. Another lane won't help.
        left = self.classes_left()
        if left is None or (left and not log.state and not unit):
            self.closed = True


def alone_in(work, say):
    """The lock on this folder, for as long as the caller keeps it: the next build would take the app away from under this run."""
    lock, told = open(work + "/lock", "a+"), 0
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.time() - told >= config.QUIET:
                told = time.time()
                lock.seek(0)
                pid, _, start = lock.read().partition(" ")
                who = f" (pid {pid}, for {queue.ago(told - float(start))})" if start else ""   # else it has only just begun
                say(f"another run in this folder is going{who}; this one starts after it. "
                    "If that is your own earlier run, stop this one and wait for that.")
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
    except build.BuildFailed as error:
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


def options(arguments):
    p = argparse.ArgumentParser(prog="ios-slim test",
        description="Builds if something changed, then runs the tests on as many simulators as this Mac has room for.",
        epilog=f"A project's settings are in its {config.FILE}. Each is explained in\n{os.path.abspath(config.__file__)}",
        formatter_class=argparse.RawDescriptionHelpFormatter)   # keep long paths intact
    p.add_argument("tests", nargs="*", metavar="TEST",
                   help="Target, Target/Class or Target/Class/test, for Swift Testing 'Target/Suite/test()'; all of them without")
    p.add_argument("--failed", action="store_true", help="only what is still failing. A run with --without, or with --animations "
                   "other than the project's, is a trial and doesn't change which those are")
    p.add_argument("--lanes", type=int, help="at most this many simulators")
    p.add_argument("--repeat", type=int, help="each test this many times, to see how often one fails")
    p.add_argument("--without", default="", metavar="PARTS",
                   help=f"leave out parts of what makes tests faster: {', '.join(xctestrun.PARTS)} (which leaves every iOS service on). "
                   "`all`: as Xcode would run the tests, on one slim simulator; `all,slim` is closest to Xcode")
    p.add_argument("--animations", choices=("on", "off"), help="off: the app shows no UIKit animations, and tests don't wait for them")
    p.add_argument("--share", choices=("classes", "tests"),
                   help="tests: a simulator with no class left helps with one still going, from its last test")
    p.add_argument("--backwards", action="store_true",
                   help="every UI test class from its last test: finds tests that lean on the one before them")
    p.add_argument("--plan", help="which test plan, if the scheme has several")
    p.add_argument("--costs", action="store_true", help="where the time goes, by kind of call")
    p.add_argument("--build", action="store_true", help="only build")
    p.add_argument("-v", "--verbose", action="store_true", help="name the tests that passed too")
    def usage_error(text):
        sys.exit(f"{text}; `ios-slim test --help` has the options")
    p.error = usage_error
    args = p.parse_args(arguments)
    if args.repeat is not None and args.repeat < 1:
        p.error("--repeat needs a number of rounds, at least 1")
    if args.failed and args.tests:
        p.error(f"--failed picks the tests itself; leave out {' '.join(args.tests)}")
    root, settings = config.project()
    own = set(settings["without"]), settings["animations"]
    settings["animations"], settings["plan"] = args.animations or settings["animations"], args.plan or settings["plan"]
    settings["share"] = args.share or settings["share"]
    settings["without"] = settings["without"] + [w for w in args.without.split(",") if w]
    args.trial = own != (set(settings["without"]), settings["animations"])   # its verdict isn't about the project's own runs
    wrong = [w for w in settings["without"] if w not in [*xctestrun.PARTS, "all"]]
    if wrong:
        p.error(f"no part called {', '.join(wrong)} to leave out; there are {', '.join(xctestrun.PARTS)} and all")
    if args.backwards and (args.repeat or "all" in settings["without"]):
        p.error("--backwards doesn't go with --repeat or --without all")
    return root, settings, args


def test(arguments):
    """(exit code, what the last line says)"""
    root, settings, args = options(arguments)
    work = root + "/.ios-slim"
    for path in (work, work + "/runs"):
        if os.path.islink(path):
            sys.exit(f"{os.path.relpath(path)} is a symbolic link, and ios-slim deletes old files in there. "
                     "Remove the link; a folder is made in its place")
    os.makedirs(work + "/runs", exist_ok=True)
    with open(work + "/.gitignore", "w") as f:
        f.write("*\n")
    def say(text):
        print(text, flush=True)
    held = alone_in(work, say)   # until this function returns
    if args.failed:
        args.tests = report.read_failed(report.failed_file(work, settings["plan"]))
        if not args.tests:
            passed = ": the last complete run with the project's own settings passed" if report.last_passed(work, settings["plan"]) else ""
            sys.exit(f"no failures on record here{passed}; run the classes you changed, or everything")
    subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    path = build.for_testing(root, settings, work, say)
    targets = xctestrun.read_targets(path)
    lib = build.libraries(say) if "all" not in settings["without"] and any(xctestrun.is_ui(t) for _, t in targets) else None
    if args.build:
        return 0, "built (no test was run)"
    for app in {t.get("UITargetAppPath") or t.get("TestHostPath", "") for _, t in targets}:
        settings["keep"] = sorted(set(settings["keep"]) | set(slim.needs(app.replace("__TESTROOT__", os.path.dirname(path)))))
    runs = sorted(n for n in config.list_dir(work + "/runs") if re.fullmatch(r"\d{8}-\d{6}-\d+", n))
    for name in runs[:-9]:
        shutil.rmtree(os.path.join(work, "runs", name), ignore_errors=True)
    folder = f"{work}/runs/{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    os.makedirs(folder)
    say(f"run: {os.path.relpath(folder)} (scheme {settings['scheme']}{', plan ' + settings['plan'] if settings['plan'] else ''})")
    try:
        results = report.Results(root, work, folder)
        plan = xctestrun.Plan(path, targets, settings, args, lib, folder)
        code = Run(plan, results).execute()
        return code, "failed" if code else "passed"
    finally:
        for name in config.list_dir(folder):
            if name.startswith("results-"):   # nobody opens them, and one is up to 100 MB
                shutil.rmtree(f"{folder}/{name}", ignore_errors=True)
