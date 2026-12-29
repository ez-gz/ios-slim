"""Collect live failures from lanes and write the verdict for runner.py.
Save the files before printing the summary: whoever stops the run meanwhile has them. Only runner.py prints RESULT."""
import contextlib, json, os, re, shlex, threading, time
from xml.etree import ElementTree

from . import config, xclog, xctestrun

SLOW = 20     # a test over this many seconds is named at the end


class Results:
    """Shared by all lanes. Each lane writes its own log and can report a failure as soon as it happens."""

    def __init__(self, root, work, folder):
        self.root, self.work, self.folder = root, work, folder
        self.lock = threading.Lock()
        self.joined = self.said = time.time()
        self.begin()
        self.logs, self.problems, self.retried = [], [], []
        self.announced = set()
        self.unfit = set()   # what the libraries left out, because this Xcode or iOS isn't what they were written for
        self.over = threading.Event()   # the tests are, so `pulse` ends
        self.times_file = os.path.join(config.HOME, "times", config.project_key(root) + ".json")
        self.times = config.read_cache(self.times_file, {})

    def begin(self):
        self.start, self.awake = time.time(), time.clock_gettime(time.CLOCK_UPTIME_RAW)   # the second one stops while the Mac sleeps

    def say(self, text):
        with self.lock:
            print(text, flush=True)
            self.said = time.time()

    def so_far(self):
        states = list(xclog.merged_state(self.logs).values())
        return f"{states.count('passed')} passed, {states.count('failed')} failed, {time.time() - self.start:.0f} s"

    def pulse(self):
        while not self.over.wait(min(config.QUIET, 1)):
            if time.time() - self.said >= config.QUIET:
                self.say("running: " + self.so_far())

    def tell(self, plan, log):
        """A failure is said, and put on record for --failed, when it happens: whoever waits may want to stop here."""
        for name, state in list(log.state.items()):
            if state == "failed" and name not in self.announced:
                self.announced.add(name)
                detail = log.errors[name][0].replace("/^src", self.root)[:200] if log.errors.get(name) else None
                self.say(f"failed: {name}" + (f"\n  {detail}" if detail is not None else ""))
        with self.lock:
            self.remember(plan, xclog.merged_state(self.logs))

    def check_run(self, plan, totals, failed):
        """Check each test, not the last summary: after a crash a new runner may report zero failures for zero tests."""
        state, rounds = totals.state, totals.rounds
        missed, never = totals.missing(plan, self.logs)
        if any(log.host_crash for log in self.logs):
            self.problems.append("unexpected exit of the test host outside a test. Check ~/Library/Logs/DiagnosticReports")
        if missed:
            self.problems.append("not everything ran, only " + ", ".join(missed))
        gone = [t for t in self.retried if t not in state]
        if gone:
            self.problems.append("stalled, and never ran again: " + ", ".join(gone))
        fewer = [f"{name} {rounds[name][1]}" for name in totals.names("passed", "skipped") if not self.enough_rounds(plan, name)]
        if fewer:
            most = max(plan.configurations.values())
            hint = " (each configuration of the test plan is one)" if most > 1 else ""
            self.problems.append(f"ran fewer than the {(plan.args.repeat or 1) * most} rounds asked for: {', '.join(fewer)}{hint}")
        if plan.lib and not any(log.loaded for log in self.logs) and any(n.split("/")[0] in plan.ui_targets for n in state):
            self.unfit.add("all in the test runner (it didn't load the library)")
        still = self.remember(plan, state, whole=not self.problems and all("/" in t for t in never))
        if never and not missed:
            swift = any("/" in t and t.split("/")[0] in plan.swift and not t.endswith(")") for t in never)
            hint = ' (Swift Testing\'s names end in "()": Target/Suite/test())' if swift else ""
            self.problems.append("no such test, or it never ran: " + ", ".join(never) + hint)
        if plan.args.backwards:
            if not plan.ui or not plan.lib or any(log.unshared or log.unordered or not log.loaded for log in self.logs):
                self.problems.append("nothing ran backwards: that takes UI tests written with XCTest, "
                                     "and ios-slim's library in the test runner")
        if not state:
            self.problems.append("no test ran" + (f"; see {self.folder}/lane-*.log" if self.logs else ""))
        elif len(totals.names("skipped")) == len(state):
            self.problems.append(f"all {len(state)} tests were skipped, so nothing was tested")
        if any(log.swift_failed for log in self.logs) and not failed:
            self.problems.append("Swift Testing reports a failure")
        return still

    def report(self, plan, lanes_used):
        totals = xclog.Totals(self.logs)
        failed, unfinished = totals.names("failed"), totals.names("started")
        still = self.check_run(plan, totals, failed)
        self.save_times(plan, totals.seconds)
        wall, bad, folder = time.time() - self.start, failed + unfinished, os.path.relpath(self.folder)
        ok = not bad and not self.problems
        lost = [tap for log in self.logs for tap in log.lost_taps]
        with open(self.folder + "/result.json", "w") as f:
            tests = {}
            for name, state in sorted(totals.state.items()):
                tests[name] = {"state": state, "seconds": round(totals.seconds.get(name, 0), 2),
                               "errors": totals.errors.get(name, []), "evidence": totals.evidence.get(name)}
                if plan.args.repeat:
                    tests[name].update(zip(("failures", "rounds"), totals.rounds.get(name, (0, 0))))
            json.dump({"ok": ok, "plan": plan.settings["plan"], "trial": plan.args.trial,
                       "seconds": round(wall, 1), "waited": round(self.start - self.joined, 1),
                       "lanes": lanes_used, "problems": self.problems, "retried": self.retried, "lost": lost, "unfit": sorted(self.unfit),
                       "tests": tests}, f, indent=1)
        self.junit(plan.settings["scheme"], totals)
        self.summary(plan, totals, lanes_used, bad, lost, wall, folder)
        choice = ["--failed"]
        if plan.args.trial and bad and not plan.args.failed:
            choice = [xctestrun.rename(plan.target_names, t) for t in plan.args.tests]
        again = shlex.join(["ios-slim", "test", *choice] + (["--plan", plan.args.plan] if plan.args.plan else []))
        if (still or bad) and plan.args.trial:
            print(f"a trial, not with the project's own settings. Run with those settings using `{again}`", flush=True)
        elif still and not ok:
            print("only those again: " + again, flush=True)
        return 0 if ok else 1

    def print_failures(self, plan, totals, bad, folder):
        for name in bad[:10]:
            how = "(never finished)" if totals.state[name] == "started" else f"({totals.seconds.get(name, 0):.1f} s)"
            if plan.args.repeat:
                how = "failed {} of {}".format(*totals.rounds.get(name, (1, 1)))
            print(f"\nFAILED {name} {how}")
            for line in totals.errors.get(name, [])[:5]:
                print("  " + line.replace("/^src", self.root)[:400])
            if name in totals.evidence:
                path = totals.evidence[name]
                print(f"  on the screen then: {path}" + (" (and .png)" if path.endswith(".txt") else ""))
        if len(bad) > 10:
            print(f"\n… and {len(bad) - 10} more, all in {folder}/result.json")

    def summary(self, plan, totals, lanes_used, bad, lost, wall, folder):
        state, seconds, rounds, costs = totals.state, totals.seconds, totals.rounds, totals.costs
        self.print_failures(plan, totals, bad, folder)
        if plan.args.verbose:
            print("\n" + "\n".join(f"{state[n]:8} {seconds.get(n, 0):6.1f} s  {n}" for n in sorted(state)))
        for text in dict.fromkeys(self.problems):
            print(f"\nPROBLEM {text}")
        print()
        if costs:
            total = costs.get("all", (0, 0))[1] or 1
            for name, (count, s) in sorted(costs.items(), key=lambda kv: -kv[1][1]):
                print(f"  {name:14} {count:6}  {s:7.1f} s  {100 * s / total:3.0f}%")
            if plan.settings["animations"] == "on" and costs.get("idle", (0, 0))[1] > total / 5:
                print("  idle is mostly the app's animations after each tap: try `--animations off`, or \"animations\": \"off\" for good")
        recovered = [name for name in self.retried if state.get(name) == "passed"]
        if recovered:
            print(f"stalled once and passed the second time: {', '.join(recovered)}")
        if lost:
            print("taps the app lost:" + "".join(f"\n  {name}: {what[:200]}" for name, what in lost[:10]))
        over = sum(log.started_over for log in self.logs)
        not_over = sum(log.not_over for log in self.logs)
        if over or not_over:
            ran = sum(n for name, (_, n, _) in rounds.items() if name.split("/")[0] in plan.ui_targets and state.get(name) != "skipped")
            message = f"started over instead of launching: {over} of {ran} UI tests"
            if not_over:
                message += f". For {not_over} the app didn't manage to: search {folder}/lane-*.log for \"didn't start over\""
            print(message)
        if self.unfit:
            print(f"these speedups don't fit this Xcode or iOS and were left out: {', '.join(sorted(self.unfit))}. "
                  f"Please report it: {config.ISSUES}")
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
        failures = sum(count for count, _, _ in rounds.values())
        ran = sum(count for _, count, _ in rounds.values())
        print(f"{len(totals.names('passed'))} passed, {len(bad)} failed, {len(totals.names('skipped'))} skipped in {wall:.0f} s "
              f"on {lanes_used} simulator{'s' * (lanes_used != 1)} ({sum(seconds.values()):.0f} s of tests)"
              + (f"; {failures} of all {ran} rounds failed" if plan.args.repeat else ""), flush=True)

    def junit(self, scheme, totals):
        """What CI services read."""
        state, seconds, errors = totals.state, totals.seconds, totals.errors
        def clean(text):
            return re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "?", text)   # XML forbids these characters
        lines = [(name, s, "\n".join(errors.get(name, []))) for name, s in sorted(state.items())]
        if self.problems:   # what is wrong with the run and no test's fault would look green
            lines.append(("ios-slim/run", "failed", "\n".join(dict.fromkeys(self.problems))))
        def count(*which):
            return str(sum(s in which for _, s, _ in lines))
        suite = ElementTree.Element("testsuite", name=clean(scheme), tests=str(len(lines)), time=f"{sum(seconds.values()):.2f}",
                                    failures=count("failed", "started"), skipped=count("skipped"))
        for name, s, said in lines:
            group, _, short = clean(name).rpartition("/")
            duration = f"{seconds.get(name, 0):.2f}"
            test = ElementTree.SubElement(suite, "testcase", classname=group.replace("/", "."), name=short, time=duration)
            if s != "passed":
                tag, text = "skipped" if s == "skipped" else "failure", clean(said)
                ElementTree.SubElement(test, tag, message=text.partition("\n")[0] or s).text = text
        ElementTree.ElementTree(suite).write(self.folder + "/junit.xml", encoding="utf-8", xml_declaration=True)

    def save_times(self, plan, seconds):
        if plan.args.repeat or any(t.count("/") == 2 for t in plan.args.tests):
            return   # one test's time, kept as its whole class's, would misplace the class next time
        new = {}
        for name, s in seconds.items():
            if "/" in name:
                key = name.rsplit("/", 1)[0]
                new[key] = round(new.get(key, 0) + s, 1)
        os.makedirs(os.path.dirname(self.times_file), exist_ok=True)
        self.times = config.read_cache(self.times_file, self.times)   # another checkout may have written since
        with open(self.times_file + f".{os.getpid()}", "w") as f:
            json.dump({**self.times, **new}, f, indent=0, sort_keys=True)
        os.replace(self.times_file + f".{os.getpid()}", self.times_file)

    def enough_rounds(self, plan, test):
        ran = sum(log.rounds.get(test, (0, 0, 0))[1] for log in list(self.logs))
        skips = sum(log.rounds.get(test, (0, 0, 0))[2] for log in list(self.logs))
        return ran >= plan.rounds(test, skips)

    def remember(self, plan, state, whole=False):
        """Keep running tests for --failed in case the run dies. Only a complete run can retire a missing test by name."""
        path, named = failed_file(self.work, plan.settings["plan"]), plan.unit + plan.ui
        bad, had = {n for n, s in state.items() if s in ("failed", "started")}, read_failed(path)
        if plan.args.trial:
            return set(had)
        still = {n for n in bad if "/" in n}
        for test in had:
            if state.get(test) == "skipped" or (state.get(test) == "passed" and self.enough_rounds(plan, test)):
                continue
            if not whole or test not in named:
                still.add(test)
        if any("/" not in n for n in bad):   # Swift Testing doesn't say where a test is: its whole target runs again
            still |= {t for t in named if t.split("/")[0] in plan.swift}
        if still != set(had):
            with open(path + ".new", "w") as f:
                f.write("".join(t + "\n" for t in sorted(still)))
            os.replace(path + ".new", path)
        return still


def failed_file(work, plan_name):
    """One for each test plan: the same test can pass in one and fail in another."""
    return work + "/failed" + (f"-{plan_name.replace('/', '-')}" if plan_name else "")


def read_failed(path):
    try:
        with open(path) as f:
            return f.read().splitlines()
    except OSError:
        return []


def last_passed(work, plan_name):
    """Whether the last run of this plan that came to its end did, trials aside."""
    for name in sorted(config.list_dir(work + "/runs"), reverse=True):
        with contextlib.suppress(OSError, ValueError), open(f"{work}/runs/{name}/result.json") as f:
            result = json.load(f)
            if result.get("plan") == plan_name and not result.get("trial"):
                return result["ok"]
