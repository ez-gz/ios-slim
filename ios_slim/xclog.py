"""Parse test output for lane.py and the benchmarks, and combine logs for report.py.
Keep this pure. Never infer a test passed from a summary."""
import collections, re

OVER = re.compile(r"^\*\* (BUILD FAILED|TEST (EXECUTE )?(SUCCEEDED|FAILED)) \*\*( \[[0-9.]+ sec\])?$")   # Xcode can be set to add the time
BUNDLE = re.compile(r"^Test Suite '(All tests|Selected tests)' (passed|failed)")
TARGET = re.compile(r"^Test Suite '(.+)\.xctest' (started|passed|failed)")
CASE = re.compile(r"^Test Case '-\[(?:([^ .]+)\.)?(\S+) ([^\]]+)\]' (started|passed|failed|skipped)(?: \(([0-9.]+) seconds\))?")
ERROR = re.compile(r"^(\S.*?:\d+): error: -\[(?:([^ .]+)\.)?(\S+) ([^\]]+)\] : (.*)")
WHOLE = r"run with \d+ tests?(?: in \d+ suites?)? (?:passed|failed) after "
# A test's name can hold any words: "login failed" passed. So the last ones on the line count, those after its last quote.
SWIFT = re.compile(r'^[^\x00-\x7f] +Test (?!run started\.|' + WHOLE + r'|case passing \d+ arguments? )'
                   r'(".+"|[^"].*?)(?: with \d+ test cases?)? '
                   r'(?:(started)\.|(passed|failed) after ([0-9.]+) seconds[^"]*|(skipped)(?:[.:].*)?)$')
SWIFT_ISSUE = re.compile(r"^✘ Test (?!run with \d+ tests?\b)(.+?) recorded an issue(?: with .*?)? at (.+?): (.*)")
SWIFT_RUN = re.compile(r"^[^\x00-\x7f] +Test (?=" + WHOLE + r")run with (\d+) .*?(passed|failed) after ")
IDLE = re.compile(r"Wait for .* to idle$")
ALLOWANCE = re.compile(r"^Test Case '-\[(?:([^ .]+)\.)?(\S+) ([^\]]+)\]' exceeded execution time allowance")
EVIDENCE = re.compile(r"^ios-slim: evidence (.*)")
CLASS = re.compile(r"^ios-slim: class (.+) (\d+)$")
RESULTS = {"Passed": "passed", "Expected Failure": "passed", "Skipped": "skipped"}   # in a result bundle. Anything else is a failure


class Log:
    """What has been read so far. Tests are "Target/Class/test"; one from Swift Testing is just its name."""

    def __init__(self):
        self.over = False
        self.ending, self.ends = None, []   # target for the next suite end, then all completed targets (None if anonymous)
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
        self.host_crash = False
        self.rounds = {}      # test: [how often it failed, ran, was skipped]. More than once with --repeat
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

    def round(self, name, state):
        """Counts one more, and says how the test stands with it: skipped only if no round passed."""
        failures, ran, skips = self.rounds.get(name, (0, 0, 0))
        self.rounds[name] = [failures + (state == "failed"), ran + 1, skips + (state == "skipped")]
        return "passed" if state == "skipped" and ran > failures + skips else state

    def lose(self):
        """What was running never ended. Its names."""
        lost = [self.test] if self.test else list(self.open)
        for name in lost:
            self.round(name, "failed")
        self.test, self.open = None, {}
        return lost

    def exact(self, nodes):
        """Resolve Swift Testing's short names and repeat counts from the result bundle. XCTest's own lines are enough."""
        groups, outcomes = {}, {}
        for full, case in cases(nodes):
            if full.removesuffix("()") not in self.state:
                groups.setdefault(plain(case["name"]), []).append((full, case))
        for short, group in groups.items():
            said, lines = self.state.pop(short, None), self.errors.pop(short, [])
            seconds = self.seconds.pop(short, 0)
            self.rounds.pop(short, None)
            alone = len(group) == 1
            # The log saw one fail or crash, and none of these did: a later run passed them all. Nobody says which it was, so all fail.
            all_fail = said in ("failed", "started") and not any("failed" in (self.state.get(full), outcome(case)) for full, case in group)
            for full, case in group:
                state = self.state[full] = "failed" if all_fail else worst([self.state.get(full, "skipped"), outcome(case)])
                self.seconds[full] = seconds if alone else case.get("durationInSeconds", 0)
                if state == "failed":
                    if lines and (alone or all_fail):
                        self.errors[full] = lines
                    else:
                        self.errors[full] = [n["name"] for n in under(case) if n.get("nodeType") == "Failure Message"]
                results = outcomes.setdefault(full, [])
                results.extend(rounds(case))
                failures = max(results.count("failed"), int(state == "failed"))
                self.rounds[full] = [failures, len(results), results.count("skipped")]

    def line(self, line):
        line = line.lstrip("\u200b")   # Swift Testing begins some of its lines with it
        if case := CASE.match(line):
            name, state = self.name(case, 1, 2, 3), case[4]
            if self.test and self.test != name and state in ("passed", "skipped"):
                return   # XCTest runs one at a time. A test can print another's result.
            self.ending = name.split("/")[0]
            self.test = name if state == "started" else None
            if state != "started":
                self.seconds[name] = self.seconds.get(name, 0) + float(case[5] or 0)
                state = self.round(name, state)
            if self.state.get(name) != "failed":   # repeated or retried: one failure is enough, and this time has to end well too
                self.state[name] = state
        elif target := TARGET.match(line):
            self.target = self.ending = target[1]
            self.said_failed |= target[2] == "failed"
        elif bundle := BUNDLE.match(line):
            self.ends.append(self.ending)
            self.target = self.ending = None
            self.said_failed |= bundle[2] == "failed"
        elif line.startswith("Restarting after unexpected exit"):
            # xcodebuild prints it after an ordinary failure too: only a test that never ended counts.
            lost = self.lose()
            if not lost and "failed" not in self.state.values():
                self.host_crash = True
            self.crashed += lost[:1]
            for name in lost:
                self.state[name] = "failed"   # with --repeat a later round may pass
                crash = "the test runner or the app crashed here; reports: ~/Library/Logs/DiagnosticReports"
                self.errors.setdefault(name, []).append(crash)
        elif line.startswith("ios-slim: "):
            self.library_line(line)
        elif line.startswith("costs: "):
            for part in line[7:].split("; "):
                if m := re.match(r"(.+) (\d+) ([0-9.]+)$", part):
                    n, s = self.costs.get(m[1], (0, 0.0))
                    self.costs[m[1]] = (n + int(m[2]), s + float(m[3]))
        elif m := ERROR.match(line):
            self.errors.setdefault(self.name(m, 2, 3, 4), []).append(f"{m[1]}: {m[5]}")
        elif line[:1] > "\x7f":
            self.swift_line(line)
        elif m := ALLOWANCE.match(line):
            name = self.name(m, 1, 2, 3)
            self.errors.setdefault(name, []).append("took longer than a test may (`allowance` in .ios-slim.json)")
        elif " t = " in line and re.search(r"s +(Tap|Type|Swipe|Press|Launch|Open|Find)", line):
            self.step = re.sub(r"^ +t = +([0-9.]+)s +", r"t=\1s ", line)
        if OVER.match(line):
            self.over = True
            self.said_failed |= "FAILED" in line

    def swift_line(self, line):
        if m := SWIFT_ISSUE.match(line):
            self.errors.setdefault(plain(m[1]), []).append(f"{m[2]}: {m[3]}")
        elif m := SWIFT.match(line):
            name, state = plain(m[1]), m[2] or m[3] or m[5]
            if state != "skipped":   # such a one never says that it started
                self.open[name] = self.open.get(name, 0) + (1 if m[2] else -1)
                if self.open[name] <= 0:
                    del self.open[name]
            if state != "started":
                self.seconds[name] = self.seconds.get(name, 0) + float(m[4] or 0)
                state = self.round(name, state)
            if self.state.get(name) != "failed":   # two suites may have a test of the same name
                self.state[name] = "started" if name in self.open and state != "failed" else state
        elif m := SWIFT_RUN.match(line):
            self.swift_failed |= m[2] == "failed"
            self.swift_runs.append(int(m[1]))

    def library_line(self, line):
        if (m := EVIDENCE.match(line)) and self.test:
            self.evidence[self.test] = m[1]
        elif m := CLASS.match(line):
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
        self.target = self.ending = None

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


def worst(states):
    return max(states, key=("skipped", "passed", "started", "failed").index)


def outcome(case):
    """A round that failed counts, whatever Xcode says of the whole."""
    nodes = [case] + [n for n in under(case) if "result" in n]
    return worst(RESULTS.get(n.get("result"), "failed") for n in nodes)


def rounds(node):
    """How it ended, for each time it ran. With arguments, a round is one of every argument."""
    children = node.get("children", [])
    arguments = [rounds(n) for n in children if n.get("nodeType") == "Arguments"]
    if arguments:
        return [worst(one) for one in zip(*arguments)]
    containers = [n for n in children if n.get("nodeType") in ("Repetition", "Test Plan Configuration", "Device", "Test Case Run")]
    return [state for n in containers for state in rounds(n)] or [RESULTS.get(node.get("result"), "failed")]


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
    ended = len(log.ends) >= bundles and (sum(n > 0 for n in log.swift_runs) >= swift or len(log.swift_runs) >= bundles)
    if ended or (log.over and quiet >= 30):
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
    # Below an error Swift draws the code, with a | on its left, and says the error again in there.
    errors = (line for line in map(str.strip, text.splitlines())
              if re.search(r"\berror:|^curl: \(\d+\)", line) and not re.match(r"\d*\s*\|", line))
    return list(dict.fromkeys(errors))


def hint(text):
    if re.search(r"macro|plug-?in", text, re.I) and re.search(r"enable|trust|validat", text, re.I):
        return "Review the macro or plugin in Xcode. Enable it only if you trust it."
    if re.search(r"deployment target|requires iOS [0-9]|minimumOSVersion", text, re.I):
        return "Check the minimum iOS. For a newer simulator runtime, ask before running `xcodebuild -downloadPlatform iOS`."
    if re.search(r"\bsigning|codesign|provisioning profile", text, re.I):
        return "Check Signing & Capabilities for the failing target in Xcode, with an iOS simulator selected."
    if re.search(r"could not resolve host|network is unreachable|not connected to the internet", text, re.I):
        return "Check network access for the build script or package download, then try again."
    if re.search(r"\bscheme\b.*(configured|shared|found|exist)|does not contain a scheme", text, re.I):
        return 'Share the scheme in Xcode, check its Test action and set "scheme" in .ios-slim.json.'


def merged_state(logs):
    """Take the worst state in any lane, independent of order. Lane.tests removes interrupted attempts before retrying."""
    merged = {}
    for log in list(logs):   # copies: the lanes are still writing
        for name, s in list(log.state.items()):
            merged[name] = worst([s, merged.get(name, s)])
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
                self.rounds[name] = [a + b for a, b in zip(more, self.rounds.get(name, (0, 0, 0)))]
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
        ran = collections.Counter(name.rpartition("/")[0] for name in state)
        missed = [f"{ran[n]} of the {count} tests of {n}" for n, count in sorted(self.classes.items()) if ran[n] < count]
        never = [t for t in plan.unit + plan.ui if not seen(state, t)]
        # The end of a target is enough if it was not asked for by name and may have no tests, or has only Swift Testing's, with
        # short names. XCTest doesn't always say whose end it is, so those are counted: first for the targets that ran tests.
        short_names = any("/" not in n for n in state)
        whole_targets = (t for t in never if "/" not in t)
        quiet = {t for t in whole_targets if not plan.args.tests or (t in plan.swift and short_names)}
        named_ends = set()
        for log in logs:
            named_ends.update(filter(None, log.ends))
        ran_tests = {name.split("/")[0] for name in state if "/" in name}
        anonymous_ends = max((log.ends.count(None) for log in logs), default=0) - plan.bundle_count(ran_tests - named_ends)
        ended = quiet if plan.bundle_count(quiet - named_ends) <= anonymous_ends else quiet & named_ends
        return missed, [t for t in never if t not in ended]
