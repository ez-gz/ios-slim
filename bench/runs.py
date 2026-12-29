"""Reads test runs for bench/where.py and bench/compare.py: ios-slim's run folders, or saved `xcodebuild test` logs."""
import datetime, glob, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ios_slim import xclog

STEP = re.compile(r"^ +t = +([0-9.]+)s( +)(.*)")   # XCTest writes "nans" outside a test
STAMP = re.compile(r"^(?:Test Suite '.*' started| +t = .*Start Test) at (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+)")
# With -parallel-testing-enabled: one line per test, no target, no steps.
CLONE = re.compile(r"^Test case '(?:-\[)?([^ .']+)[ .]([^\]'(]+)(?:\(\))?\]?' (passed|failed|skipped) on '.*' \(([0-9.]+) seconds\)")


class Attempt:
    """One go at one test. `steps`: (seconds since it started, depth, text). `state`: passed, failed, skipped, or lost: it
    started and never ended, because it stalled or crashed."""
    def __init__(self, test, state="lost", seconds=0.0):
        self.test, self.state, self.seconds, self.steps, self.began, self.crashed = test, state, seconds, [], None, False


class Run:
    def __init__(self, name, attempts, began=None, result=None):
        self.name, self.attempts, self.began, self.result = name, attempts, began, result or {}

    def states(self):
        """Each test's verdict, by ios-slim's rule: one that failed or crashed once stays failed; stalled, then passed is passed."""
        rank = {"lost": 0, "skipped": 1, "passed": 2, "failed": 3}
        out = {}
        for a in self.attempts:
            out[a.test] = max(out.get(a.test, "lost"), "failed" if a.crashed else a.state, key=rank.get)
        return {t: "failed" if s == "lost" else s for t, s in out.items()}


def read(lines):
    """(attempts, when the first one began)"""
    attempts, first, now, lost, target, swifts = [], None, None, None, None, []   # swifts: Swift Testing runs several at once
    for line in lines:
        stamp, step = STAMP.match(line), STEP.match(line)
        if now and (line.startswith(("Restarting after unexpected exit", "Test Suite '")) or " started" in line and xclog.CASE.match(line)):
            lost, now = now, None
            if line.startswith("Restarting"):
                lost.crashed = True
        if line.startswith("Restarting after unexpected exit"):
            attempts += [Attempt(name) for name in swifts]
            for a in attempts[len(attempts) - len(swifts):]:
                a.crashed = True
            swifts = []
        if stamp:
            at = datetime.datetime.strptime(stamp[1], "%Y-%m-%d %H:%M:%S.%f")
            first = first or at
            if lost and lost.began:   # what it cost is the time until the tests went on
                lost.seconds = max(lost.seconds, (at - lost.began).total_seconds())
            lost = None
            if step and now:
                now.began = at
        if step:
            if now:
                now.steps.append((float(step[1]), len(step[2]) // 4, step[3].strip()))
                now.seconds = float(step[1])
            continue
        if xclog.TARGET.match(line):
            target = xclog.TARGET.match(line)[1]
        case, clone, swift = xclog.CASE.match(line), CLONE.match(line), xclog.SWIFT.match(line)
        if case and case[4] == "started":
            now = Attempt("/".join([target or case[1] or "?", case[2], case[3]]))
            attempts.append(now)
        elif case and now:
            now.state, now.seconds, now = case[4], float(case[5] or 0), None
        elif clone:
            attempts.append(Attempt(f"{clone[1]}/{clone[2]}", clone[3], float(clone[4])))
        elif swift and swift[2]:
            swifts.append(xclog.plain(swift[1]))
        elif swift:
            if not swift[5] and xclog.plain(swift[1]) in swifts:   # a skipped one never says that it started
                swifts.remove(xclog.plain(swift[1]))
            attempts.append(Attempt(xclog.plain(swift[1]), swift[3] or swift[5], float(swift[4] or 0)))
    return attempts, first


def load(path):
    """The runs at a path: a log, a run's folder, or a folder of either."""
    lanes = sorted(glob.glob(glob.escape(path) + "/lane-*.log"))
    result = {}
    if os.path.exists(path + "/result.json"):
        with open(path + "/result.json") as f:
            result = json.load(f)
    if os.path.isdir(path) and not lanes and not result:
        inside = sorted(os.path.join(path, n) for n in os.listdir(path))
        return [r for p in inside if p.endswith(".log") or os.path.isdir(p) for r in load(p)]
    attempts, began = [], []
    for log in lanes or ([] if result else [path]):
        with open(log, errors="replace") as f:
            more, first = read(f)
        attempts += more
        began += [first] if first else []
    if not lanes:
        attempts += [Attempt(t) for t in result.get("retried", [])]
        for name, test in result.get("tests", {}).items():
            state = "lost" if test["state"] == "started" else test["state"]
            attempts.append(Attempt(name, state, test["seconds"]))
    name = os.path.basename(path.rstrip("/"))
    if not began and result and re.fullmatch(r"\d{8}-\d{6}-\d+", name):
        try:
            began.append(datetime.datetime.strptime(name.rsplit("-", 1)[0], "%Y%m%d-%H%M%S"))
        except ValueError:
            pass
    return [Run(name, attempts, min(began, default=None), result)] if attempts else []


def load_all(paths):
    for p in paths:
        if not os.path.exists(p):
            raise SystemExit(f"no such file or folder: {p}")
    found = [r for p in paths for r in load(p)]
    if not found:
        raise SystemExit("no test in " + ", ".join(paths) + ": is it what `xcodebuild test` printed, not passed through a formatter?")
    return found


def same_names(found):
    """Logs of parallel testing leave the target out of a test's name. If one does, leave it out everywhere."""
    if any(a.test.count("/") == 1 for r in found for a in r.attempts):
        for a in (a for r in found for a in r.attempts):
            a.test = "/".join(a.test.split("/")[-2:])


def short(text, width):
    return text if len(text) <= width else text[:width - 3] + "..."
