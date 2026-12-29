"""Parse test output for lane.py and the benchmarks, and combine logs for report.py.
Keep this pure. Never infer a test passed from a summary."""
import re

OVER = re.compile(r"^\*\* (BUILD FAILED|TEST (EXECUTE )?(SUCCEEDED|FAILED)) \*\*( \[[0-9.]+ sec\])?$")   # Xcode can be set to add the time
BUNDLE = re.compile(r"^Test Suite '(All tests|Selected tests)' (passed|failed)")
TARGET = re.compile(r"^Test Suite '(.+)\.xctest' (started|passed|failed)")
CASE = re.compile(r"^Test Case '-\[(?:([^ .]+)\.)?(\S+) ([^\]]+)\]' (started|passed|failed|skipped)(?: \(([0-9.]+) seconds\))?")
ERROR = re.compile(r"^(\S.*?:\d+): error: -\[(?:([^ .]+)\.)?(\S+) ([^\]]+)\] : (.*)")
# A test's name can hold any words: "login failed" passed. So the last ones on the line count, those after its last quote.
SWIFT = re.compile(r'^[^\x00-\x7f] +Test (?!run |case )(".+"|[^"].*?)(?: with \d+ test cases?)? (?:(started)\.|(passed|failed) after ([0-9.]+) seconds[^"]*|(skipped)(?:[.:].*)?)$')
SWIFT_ISSUE = re.compile(r"^✘ Test (?!run with)(.+?) recorded an issue(?: with .*?)? at (\S+): (.*)")
SWIFT_RUN = re.compile(r"^[^\x00-\x7f] +Test run with (\d+) tests?\b.* (passed|failed) after ")   # the sign is a third one after a known issue
IDLE = re.compile(r"Wait for .* to idle$")
ALLOWANCE = re.compile(r"^Test Case '-\[(?:([^ .]+)\.)?(\S+) ([^\]]+)\]' exceeded execution time allowance")
EVIDENCE = re.compile(r"^ios-slim: evidence (.*)")
CLASS = re.compile(r"^ios-slim: class (.+) (\d+)$")


class Log:
    """What has been read so far. Tests are "Target/Class/test"; one from Swift Testing is just its name."""

    def __init__(self):
        self.over, self.bundles = False, 0
        self.ended, self.nameless, self.named = set(), 0, False   # targets that said their end, and how many ended without a name or a test of XCTest's
        self.said_failed = False   # xcodebuild or XCTest said so of the whole, whatever the tests' own lines say
        self.swift_runs = []   # how many tests each of Swift Testing's runs had, one run for a bundle
        self.state, self.seconds, self.errors, self.evidence = {}, {}, {}, {}
        self.crashed, self.classes, self.costs = [], {}, {}   # classes: how many tests each has
        self.target = None    # the bundle whose tests are running: an Objective-C test's own line doesn't name it
        self.lost_taps = []   # the app says they did nothing: (test, what the library did about it)
        self.started_over = self.not_over = 0   # tests for which the app did so instead of being launched, or tried to
        self.gave_way = self.unshared = self.unordered = False
        self.loaded = False   # ios-slim's library is in the test runner, and has said by now if it can't share classes
        self.swift_failed = False
        self.rounds = {}      # test: [how often it failed, how often it ran]. More than once with --repeat
        self.test = None      # the one that has started and not ended
        self.open = {}        # the same for Swift Testing, which runs several at once: how many of each name
        self.last, self.rest = "", ""
        self.step, self.tail = "", []

    def read(self, text):
        *lines, self.rest = (self.rest + text).split("\n")
        for line in lines:
            self.line(line)
        self.tail = (self.tail + [line for line in lines if line.strip()])[-20:]
        if self.rest or lines:
            self.last = self.rest or lines[-1]
        return self

    def name(self, m, module, *rest):
        return "/".join([self.target or m[module] or "?", *(m[i] for i in rest)])

    def round(self, name, failed):
        failures, ran = self.rounds.get(name, (0, 0))
        self.rounds[name] = [failures + failed, ran + 1]

    def lose(self):
        """What was running never ended. Its names."""
        lost = [self.test] if self.test else list(self.open)
        for name in lost:
            self.round(name, True)
        self.test, self.open = None, {}
        return lost

    def exact(self, nodes):
        """Swift Testing's lines name a test but not where it is, and nobody says that a test asked for doesn't exist. Xcode's result
        bundle (`xcresulttool get test-results tests`) knows, and has each round of --repeat. XCTest's own lines are enough."""
        states = {"Passed": "passed", "Expected Failure": "passed", "Skipped": "skipped"}   # anything else is a failure
        groups, times = {}, {}
        for full, case in cases(nodes):
            if full.removesuffix("()") not in self.state:
                groups.setdefault(plain(case["name"]), []).append((full, case))
        for short, group in groups.items():
            said, lines = self.state.pop(short, None), self.errors.pop(short, [])
            seconds, _ = self.seconds.pop(short, 0), self.rounds.pop(short, None)
            alone = len(group) == 1
            # The log saw one fail or crash, and none of these did: a later run passed them all. Nobody says which it was, so all fail.
            all_fail = said in ("failed", "started") and not any(
                self.state.get(full) == "failed" or case.get("result") not in states for full, case in group)
            for full, case in group:
                failed = all_fail or self.state.get(full) == "failed"   # whatever a later run says
                state = self.state[full] = "failed" if failed else states.get(case.get("result"), "failed")
                self.seconds[full] = seconds if alone else case.get("durationInSeconds", 0)
                below = list(under(case))
                if state == "failed":
                    self.errors[full] = lines if lines and (alone or all_fail) else [n["name"] for n in below if n.get("nodeType") == "Failure Message"]
                times[full] = times.get(full, []) + rounds(case)
                self.rounds[full] = [max(sum(times[full]), int(state == "failed")), len(times[full])]

    def line(self, line):
        line = line.lstrip("\u200b")   # Swift Testing begins some of its lines with it
        case = CASE.match(line)
        if case:
            name, self.named = self.name(case, 1, 2, 3), True
            if case[4] == "started":
                self.test = name
                if self.state.get(name) != "failed":   # repeated: this time has to end well too
                    self.state[name] = "started"
            else:
                self.test = None
                # A repeated or retried test that failed once stays failed.
                if self.state.get(name) != "failed":
                    self.state[name] = case[4]
                self.round(name, case[4] == "failed")
                self.seconds[name] = self.seconds.get(name, 0) + float(case[5] or 0)
        elif TARGET.match(line):
            self.target, how = TARGET.match(line).groups()
            self.named = True
            self.ended |= {self.target} if how != "started" else set()
        elif BUNDLE.match(line):
            self.bundles += 1
            self.nameless, self.named = self.nameless + (not self.named), False
            self.said_failed |= BUNDLE.match(line)[2] == "failed"
        elif line.startswith("Restarting after unexpected exit"):
            # xcodebuild prints it after an ordinary failure too: only a test that never ended counts.
            lost = self.lose()
            self.crashed += lost[:1]
            for name in lost:
                self.state[name] = "failed"   # with --repeat a later round may pass
                self.errors.setdefault(name, []).append("the test runner or the app crashed here; reports: ~/Library/Logs/DiagnosticReports")
        elif line.startswith("ios-slim: "):
            self.library_line(line)
        elif line.startswith("costs: "):
            for part in line[7:].split("; "):
                m = re.match(r"(.+) (\d+) ([0-9.]+)$", part)
                if m:
                    n, s = self.costs.get(m[1], (0, 0.0))
                    self.costs[m[1]] = (n + int(m[2]), s + float(m[3]))
        elif ERROR.match(line):
            m = ERROR.match(line)
            self.errors.setdefault(self.name(m, 2, 3, 4), []).append(f"{m[1]}: {m[5]}")
        elif line[:1] > "\x7f":
            self.swift_line(line)
        elif ALLOWANCE.match(line):
            name = self.name(ALLOWANCE.match(line), 1, 2, 3)
            self.errors.setdefault(name, []).append("took longer than a test may (`allowance` in .ios-slim.json)")
        elif " t = " in line and re.search(r"s +(Tap|Type|Swipe|Press|Launch|Open|Find)", line):
            self.step = re.sub(r"^ +t = +([0-9.]+)s +", r"t=\1s ", line)
        if OVER.match(line):
            self.over = True
            self.said_failed |= "FAILED" in line

    def swift_line(self, line):
        if SWIFT_ISSUE.match(line):
            m = SWIFT_ISSUE.match(line)
            self.errors.setdefault(plain(m[1]), []).append(f"{m[2]}: {m[3]}")
        elif SWIFT.match(line):
            m = SWIFT.match(line)
            name = plain(m[1])
            if not m[5]:   # a skipped one never says that it started
                self.open[name] = self.open.get(name, 0) + (1 if m[2] else -1)
                if self.open[name] <= 0:
                    del self.open[name]
            if m[3] == "failed" or self.state.get(name) != "failed":   # two suites may have a test of the same name
                self.state[name] = "failed" if m[3] == "failed" else "started" if name in self.open else m[3] or m[5]
            if not m[2]:
                self.seconds[name] = self.seconds.get(name, 0) + float(m[4] or 0)
                self.round(name, m[3] == "failed")
        elif SWIFT_RUN.match(line):
            m = SWIFT_RUN.match(line)
            self.swift_failed |= m[2] == "failed"
            self.swift_runs.append(int(m[1]))

    def library_line(self, line):
        if EVIDENCE.match(line) and self.test:
            self.evidence[self.test] = EVIDENCE.match(line)[1]
        elif CLASS.match(line):
            m = CLASS.match(line)
            self.classes[m[1]] = max(int(m[2]), self.classes.get(m[1], 0))   # after a stall it is told fewer
            self.loaded = True
        elif line == "ios-slim: loaded into the test runner":
            self.loaded = True
        elif line.startswith("ios-slim: lost tap, "):
            self.lost_taps.append((self.test or "?", line.partition(", ")[2]))
        elif line == "ios-slim: the app started over":
            self.started_over += 1
        elif line.startswith("ios-slim: the app didn't start over"):
            self.not_over += 1
        elif line == "ios-slim: gave way":
            self.gave_way = True
        elif line == "ios-slim: can't share classes":
            self.unshared = True
        elif line == "ios-slim: can't change the order of tests":
            self.unordered = True

    def cut(self):
        """The test runner has gone: nothing is running, and what comes next is a new one's."""
        self.read("\n")   # its last line may have no end
        self.lose()

    def running(self):
        """The test that has started and not ended, or one of them."""
        return self.test or next(iter(self.open), None)

    def finished(self):
        """XCTest's that are through. Swift Testing's take no time, and run again after a stall."""
        return [name for name, state in self.state.items() if state != "started" and "/" in name and not name.endswith(")")]


def cases(nodes, bundle=None):
    """("Target/Suite/test()", the node) of each test case in a result bundle."""
    for node in nodes:
        if node.get("nodeType") == "Test Case":
            yield f"{bundle}/{node['nodeIdentifier']}", node
        else:
            yield from cases(node.get("children", []), node["name"] if node.get("nodeType", "").endswith("test bundle") else bundle)


def under(node):
    for one in node.get("children", []):
        yield one
        yield from under(one)


def rounds(node):
    """Whether it failed, for each time it ran. With arguments, a round is one of every argument."""
    below = lambda *kinds: [rounds(n) for n in node.get("children", []) if n.get("nodeType") in kinds]
    return ([any(one) for one in zip(*below("Arguments"))] or sum(below("Repetition", "Test Plan Configuration", "Device", "Test Case Run"), [])
            or [node.get("result") == "Failed"])


def seen(state, item):
    """Whether there is a result of this test, or of one in this class or target."""
    return any(n == item or n.startswith(item + "/") for n in state)


def plain(name):
    """A Swift Testing name. Its slashes are changed: one means Target/Class/test everywhere else."""
    return name.strip('"').replace("/", "\u2215")


def why_stop(log, quiet, bundles, idle_after, silence, swift=0):
    """(why to stop waiting for this xcodebuild, a detail) or None. `quiet`: seconds since it last printed anything.
    `bundles`: how many have to end. `swift`: how many of them have Swift Testing's tests, which begin after XCTest's part has
    ended. A bundle without any may say so too, "0 tests". xcodebuild's last line alone isn't enough: a test can print it."""
    ended = log.bundles >= bundles and (sum(n > 0 for n in log.swift_runs) >= swift or len(log.swift_runs) >= bundles)
    if ended or log.over and quiet >= 30:
        return "over", ""
    if len(log.crashed) >= 3:   # one that crashes in every test would be restarted once for each, ~18 s a time
        return "crashed", log.crashed[-1]
    # The slowest healthy "wait to idle" in 2,489 was 1.8 s. A test logs a line at least every 0.3 s.
    if quiet >= idle_after and IDLE.search(log.last):
        return "idle", f"the app never went idle for {int(quiet)} s"
    if quiet >= silence and log.running():
        return "silent", f"the test runner said nothing for {int(quiet)} s"
    return None


def build_errors(text):
    """The errors of a build, each once, the first ones first."""
    seen = {}
    for line in map(str.strip, text.splitlines()):
        # Below an error Swift draws the code, with a | on its left, and says the error again in there.
        if re.search(r"\b(error|fatal error):", line) and not re.match(r"\d*\s*\|", line):
            seen[line] = True
    return list(seen)


def merged_state(logs):
    """Every test's, over all lanes: the worst anywhere, so their order doesn't matter. What ios-slim cut off itself and runs again
    isn't in a lane's log any more (Lane.tests)."""
    worst, merged = ("skipped", "passed", "started", "failed"), {}
    for log in list(logs):   # copies: the lanes are still writing
        for name, s in list(log.state.items()):
            merged[name] = max(s, merged.get(name, s), key=worst.index)
    return merged


class Totals:
    """One result per test across lanes and retries."""

    def __init__(self, logs):
        self.state = merged_state(logs)
        self.seconds, self.errors, self.evidence = {}, {}, {}
        self.costs, self.classes, self.rounds = {}, {}, {}
        for log in logs:
            for name, s in log.seconds.items():
                self.seconds[name] = self.seconds.get(name, 0) + s
            for name, more in log.rounds.items():
                self.rounds[name] = [a + b for a, b in zip(more, self.rounds.get(name, (0, 0)))]
            self.errors.update(log.errors)
            self.evidence.update(log.evidence)
            for name, count in log.classes.items():
                self.classes[name] = max(count, self.classes.get(name, 0))
            for name, (count, s) in log.costs.items():
                n, total = self.costs.get(name, (0, 0.0))
                self.costs[name] = (n + count, total + s)

    def names(self, *states):
        return sorted(name for name, state in self.state.items() if state in states)

    def missing(self, plan, logs):
        """(classes that ran only partly or not at all, tests asked for that never ran)"""
        state = self.state
        ran = {}
        for name in state:
            ran[name.rpartition("/")[0]] = ran.get(name.rpartition("/")[0], 0) + 1
        missed = [f"{ran.get(n, 0)} of the {count} tests of {n}" for n, count in sorted(self.classes.items()) if ran.get(n, 0) < count]
        never = [t for t in plan.unit + plan.ui if not seen(state, t)]
        # The end of a target is enough if it was not asked for by name and may have no tests, or has only Swift Testing's, with
        # short names. XCTest doesn't always say whose end it is, so those are counted.
        quiet = {t for t in never if "/" not in t and (not plan.args.tests or t in plan.swift and any("/" not in n for n in state))}
        silent = quiet.difference(*(log.ended for log in logs))
        ended = quiet - silent if plan.bundle_count(silent) > max((log.nameless for log in logs), default=0) else quiet
        return missed, [t for t in never if t not in ended]
