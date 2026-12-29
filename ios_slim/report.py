"""Collect live failures from lanes and write the verdict for runner.py.
Save the files before printing the summary: whoever stops the run meanwhile has them. Only runner.py prints RESULT."""
import contextlib, json, os, re, threading, time
from xml.etree import ElementTree

from . import config, xclog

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
        try:
            with open(self.times_file) as f:
                self.times = json.load(f)
        except (OSError, ValueError):
            self.times = {}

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
                self.say(f"failed: {name}" + (f"\n  {log.errors[name][0].replace('/^src', self.root)[:200]}" if log.errors.get(name) else ""))
        with self.lock:
            self.remember(plan, xclog.merged_state(self.logs))

    def report(self, plan, lanes_used):
        """From each test's own line, never from the last "Executed N tests, with 0 failures": after a crash the runner starts
        again and prints that about nothing."""
        totals = xclog.Totals(self.logs)
        state, seconds, rounds = totals.state, totals.seconds, totals.rounds
        failed, unfinished = totals.names("failed"), totals.names("started")
        missed, never = totals.missing(plan, self.logs)
        if missed:
            self.problems.append("not everything ran, only " + ", ".join(missed))
        gone = [t for t in self.retried if t not in state]
        if gone:
            self.problems.append("stalled, and never ran again: " + ", ".join(gone))
        # A test that is skipped from the start may have one round only: Swift Testing doesn't repeat it.
        ran = {n: rounds.get(n, (0, 0))[1] for n, s in state.items() if s in ("passed", "skipped")}
        repeat, most = plan.args.repeat or 1, max(plan.configurations.values())
        fewer = [f"{n} {ran[n]}" for n in sorted(ran) if ran[n] < plan.rounds(n) and (state[n], ran[n]) != ("skipped", plan.rounds(n) // repeat)]
        if fewer:
            self.problems.append(f"ran fewer than the {repeat * most} rounds asked for: " + ", ".join(fewer) + (" (each configuration of the test plan is one)" if most > 1 else ""))
        if plan.lib and not any(log.loaded for log in self.logs) and any(n.split("/")[0] in plan.ui_targets for n in state):
            self.unfit.add("all in the test runner (it didn't load the library)")
        still = self.remember(plan, state, whole=not self.problems and all("/" in t for t in never))
        if never and not missed:
            swift = any("/" in t and t.split("/")[0] in plan.swift and not t.endswith(")") for t in never)
            self.problems.append("no such test, or it never ran: " + ", ".join(never) + (' (Swift Testing\'s names end in "()": Target/Suite/test())' if swift else ""))
        if plan.args.backwards and (not plan.ui or not plan.lib or any(log.unshared or log.unordered or not log.loaded for log in self.logs)):
            self.problems.append("nothing ran backwards: that takes UI tests written with XCTest, and ios-slim's library in the test runner")
        if not state:
            self.problems.append("no test ran" + (f"; see {self.folder}/lane-*.log" if self.logs else ""))
        elif len(totals.names("skipped")) == len(state):
            self.problems.append(f"all {len(state)} tests were skipped, so nothing was tested")
        if any(log.swift_failed for log in self.logs) and not failed:
            self.problems.append("Swift Testing reports a failure")
        self.save_times(plan, seconds)
        wall, bad, folder = time.time() - self.start, failed + unfinished, os.path.relpath(self.folder)
        ok = not bad and not self.problems
        lost = [tap for log in self.logs for tap in log.lost_taps]
        # The files first: whoever stops us while we talk has them.
        with open(self.folder + "/result.json", "w") as f:
            json.dump({"ok": ok, "plan": plan.settings["plan"], "trial": plan.args.trial, "seconds": round(wall, 1), "waited": round(self.start - self.joined, 1),
                       "lanes": lanes_used, "problems": self.problems, "retried": self.retried, "lost": lost, "unfit": sorted(self.unfit),
                       "tests": {n: {"state": s, "seconds": round(seconds.get(n, 0), 2), "errors": totals.errors.get(n, []), "evidence": totals.evidence.get(n),
                                     **(dict(zip(("failures", "rounds"), rounds.get(n, (0, 0)))) if plan.args.repeat else {})}
                                 for n, s in sorted(state.items())}}, f, indent=1)
        self.junit(plan.settings["scheme"], totals)
        self.summary(plan, totals, lanes_used, bad, lost, wall, folder)
        again = "ios-slim test --failed" + (f" --plan {plan.args.plan}" if plan.args.plan else "")
        if still and plan.args.trial:
            print(f"a trial, not with the project's own settings: `{again}` still runs what failed with those", flush=True)
        elif still and not ok:
            print("only those again: " + again, flush=True)
        return 0 if ok else 1

    def summary(self, plan, totals, lanes_used, bad, lost, wall, folder):
        state, seconds, rounds = totals.state, totals.seconds, totals.rounds
        errors, evidence, costs = totals.errors, totals.evidence, totals.costs
        for name in bad[:10]:
            how = "(never finished)" if state[name] == "started" else f"({seconds.get(name, 0):.1f} s)"
            print(f"\nFAILED {name} " + ("failed {} of {}".format(*rounds.get(name, (1, 1))) if plan.args.repeat else how))
            for line in errors.get(name, [])[:5]:
                print("  " + line.replace("/^src", self.root)[:400])
            if name in evidence:
                print(f"  on the screen then: {evidence[name]}" + (" (and .png)" if evidence[name].endswith(".txt") else ""))
        if len(bad) > 10:
            print(f"\n… and {len(bad) - 10} more, all in {folder}/result.json")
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
        if self.retried:
            print(f"stalled once and passed the second time: {', '.join(self.retried)}")
        if lost:
            print("taps the app lost:" + "".join(f"\n  {name}: {what[:200]}" for name, what in lost[:10]))
        over, not_over = (sum(getattr(log, name) for log in self.logs) for name in ("started_over", "not_over"))
        if over or not_over:
            ran = sum(n for name, (_, n) in rounds.items() if name.split("/")[0] in plan.ui_targets and state.get(name) != "skipped")
            print(f"started over instead of launching: {over} of {ran} UI tests"
                  + (f". For {not_over} the app didn't manage to: search {folder}/lane-*.log for \"didn't start over\"" if not_over else ""))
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
        print(f"{len(totals.names('passed'))} passed, {len(bad)} failed, {len(totals.names('skipped'))} skipped in {wall:.0f} s "
              f"on {lanes_used} simulator{'s' * (lanes_used != 1)} ({sum(seconds.values()):.0f} s of tests)"
              + (f"; {failures} of all {ran} rounds failed" if plan.args.repeat else ""), flush=True)

    def junit(self, scheme, totals):
        """What CI services read."""
        state, seconds, errors = totals.state, totals.seconds, totals.errors
        clean = lambda text: re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "?", text)   # XML has no place for the others
        lines = [(name, s, "\n".join(errors.get(name, []))) for name, s in sorted(state.items())]
        if self.problems:   # what is wrong with the run and no test's fault would look green
            lines.append(("ios-slim/run", "failed", "\n".join(dict.fromkeys(self.problems))))
        count = lambda *which: str(sum(s in which for _, s, _ in lines))
        suite = ElementTree.Element("testsuite", name=clean(scheme), tests=str(len(lines)), time=f"{sum(seconds.values()):.2f}",
                                    failures=count("failed", "started"), skipped=count("skipped"))
        for name, s, said in lines:
            group, _, short = clean(name).rpartition("/")
            test = ElementTree.SubElement(suite, "testcase", classname=group.replace("/", "."), name=short, time=f"{seconds.get(name, 0):.2f}")
            if s != "passed":
                ElementTree.SubElement(test, "skipped" if s == "skipped" else "failure", message=clean(said).split("\n")[0] or s).text = clean(said)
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
        with contextlib.suppress(OSError, ValueError):   # another checkout's run may have written since
            with open(self.times_file) as f:
                self.times = json.load(f)
        with open(self.times_file + f".{os.getpid()}", "w") as f:
            json.dump({**self.times, **new}, f, indent=0, sort_keys=True)
        os.replace(self.times_file + f".{os.getpid()}", self.times_file)

    def remember(self, plan, state, whole=False):
        """What is still failing, for --failed: a skip takes a test off the list, or a pass in every round. While the tests run, those that are running
        are on it too, because a run that is killed says nothing more. `whole`: nothing cut the run short, so what was asked
        for by name and isn't in `state` is no test any more. A trial changes nothing."""
        path, named = failed_file(self.work, plan.settings["plan"]), plan.unit + plan.ui
        bad, had = {n for n, s in state.items() if s in ("failed", "started")}, read_failed(path)
        if plan.args.trial:
            return bad.union(had)
        through = lambda t: state.get(t) == "skipped" or state.get(t) == "passed" and sum(log.rounds.get(t, (0, 0))[1] for log in list(self.logs)) >= plan.rounds(t)
        still = {t for t in had if not through(t) and not (whole and t in named)} | {n for n in bad if "/" in n}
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
        with contextlib.suppress(OSError, ValueError):
            with open(f"{work}/runs/{name}/result.json") as f:
                result = json.load(f)
            if result.get("plan") == plan_name and not result.get("trial"):
                return result["ok"]
