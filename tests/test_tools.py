"""The measuring tools, on small made-up logs: what they add up, and that the examples in their docstrings are what they print."""
import ast, itertools, os, re, shutil, statistics, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = ROOT + "/tests/fixtures"
sys.path.insert(0, ROOT + "/bench")
import compare, runs, where


def tool(name, *arguments, cwd=FIXTURES):
    out = subprocess.run([sys.executable, f"{ROOT}/bench/{name}.py", *arguments], cwd=cwd, capture_output=True, text=True)
    return out.returncode, out.stdout + out.stderr


def attempt(text, seconds):
    a = runs.Attempt("T/C/t", "passed", seconds)
    a.steps = [(float(t), depth, step) for t, depth, step in text]
    return a


def kinds(text, seconds):
    out = {}
    for x in where.pieces(attempt(text, seconds)):
        out[x.kind] = round(out.get(x.kind, 0) + x.seconds, 2)
    return out


class Examples(unittest.TestCase):
    def test_line_length(self):
        for folder in ("ios_slim", "tests", "bench", "inject"):
            for path in (Path(ROOT) / folder).rglob("*"):
                if path.suffix in (".py", ".sh", ".swift", ".c", ".m") or path.parent.name == "bin":
                    for number, line in enumerate(path.read_text().splitlines(), 1):
                        self.assertLessEqual(len(line), 140, f"{path.relative_to(ROOT)}:{number}")

    def test_docstrings_show_what_is_printed(self):
        for module, arguments in ((where, ["plain.log"]), (compare, ["before", "--", "after"])):
            code, out = tool(module.__name__, *arguments)
            self.assertEqual(code, 0, out)
            example = module.__doc__.split("Example:\n")[1].splitlines()
            printed = [line.rstrip() for line in out.splitlines()]
            for line in example:
                if line.strip() != "...":
                    self.assertIn(line[4:], printed, module.__name__)

    def test_help_and_wrong_arguments(self):
        for name in ("where", "compare"):
            self.assertEqual(tool(name, "--help")[0], 0)
            self.assertNotEqual(tool(name, "nowhere", "--", "nowhere")[0], 0)
        self.assertIn("give the runs before", tool("compare", "before", "after")[1])

    def test_they_parse_as_python_3_9(self):
        for name in ("runs", "where", "compare"):
            with open(f"{ROOT}/bench/{name}.py") as f:
                ast.parse(f.read(), feature_version=(3, 9))


class Reading(unittest.TestCase):
    def test_a_crash_costs_until_the_tests_go_on(self):
        run, = runs.load(FIXTURES + "/plain.log")
        self.assertEqual([(a.test.split("/")[-1], a.state, round(a.seconds, 1)) for a in run.attempts],
                         [("testRounding", "passed", 0.0), ("testCheckout", "passed", 12.3),
                          ("testCrash", "lost", 20.0), ("testEmpty", "failed", 9.0)])
        self.assertEqual(run.states()["ShopUITests/CartTests/testCrash"], "failed")

    def test_a_swift_test_that_crashed_and_then_passed_failed(self):
        attempts, _ = runs.read(["◇ Test buy() started.", "Restarting after unexpected exit, crash, or test timeout",
                                 "◇ Test buy() started.", "✔ Test buy() passed after 0.1 seconds."])
        self.assertEqual(runs.Run("one", attempts).states(), {"buy()": "failed"})
        attempts, _ = runs.read(["◇ Test buy() started.", "➜ Test buy() skipped.",
                                 "Restarting after unexpected exit", "✔ Test buy() passed after 0.1 seconds."])
        self.assertEqual(runs.Run("one", attempts).states(), {"buy()": "failed"})

    def test_a_folder_of_runs_is_each_of_them_with_all_lanes(self):
        found = runs.load(FIXTURES + "/before")
        self.assertEqual(len(found), 4)
        run = found[1]
        self.assertEqual(run.states(), {n: t["state"] for n, t in run.result["tests"].items()})
        self.assertEqual([a.state for a in run.attempts if a.test.endswith("/testCoupon")], ["lost", "passed"])

    def test_result_json_alone_is_enough(self):
        with tempfile.TemporaryDirectory() as folder:
            source = sorted(os.listdir(FIXTURES + "/before"))[1]
            shutil.copy(f"{FIXTURES}/before/{source}/result.json", folder)
            run, = runs.load(folder)
        self.assertEqual(sorted(a.state for a in run.attempts), ["lost", "passed", "passed", "passed"])

    def test_parallel_logs_compare_with_the_others(self):
        found = runs.load(FIXTURES + "/parallel.log") + runs.load(FIXTURES + "/before")
        runs.same_names(found)
        self.assertEqual(found[0].states(), {"CartTests/testCheckout": "passed", "SearchTests/testEmpty": "failed",
                                            "SearchTests/testObjC": "passed"})
        self.assertIn("CartTests/testCheckout", found[1].states())
        self.assertIn("Parallel testing", tool("where", "parallel.log")[1])

    def test_failed_once_stays_failed(self):
        run = runs.Run("r", [runs.Attempt("t", "failed", 1), runs.Attempt("t", "passed", 1)])
        self.assertEqual(run.states(), {"t": "failed"})


class Where(unittest.TestCase):
    def test_every_second_is_counted_once(self):
        for run in runs.load(FIXTURES + "/plain.log") + runs.load(FIXTURES + "/before"):
            for a in run.attempts:
                if a.steps:
                    self.assertAlmostEqual(sum(x.seconds for x in where.pieces(a)), a.seconds, places=6)

    def test_waits(self):
        check = "Checking existence of `X`"
        self.assertEqual(kinds([(0, 0, check)], 1), {"looks": 1})
        self.assertEqual(kinds([(0, 0, check), (1, 0, check), (2, 0, check)], 2.5), {"waiting": 2, "looks": .5})
        self.assertEqual(kinds([(0, 0, check), (1, 0, "Find the X")], 2), {"looks": 2})   # is it there, what does it say
        self.assertEqual(kinds([(0, 0, "Find the X"), (1, 0, "Find the X"), (2, 0, "Find the X")], 3), {"waiting": 2, "looks": 1})
        self.assertEqual(kinds([(0, 0, check), (1, 0, "Checking existence of `Y`")], 2), {"looks": 2})

    def test_xctests_own_wait(self):
        steps = [(0, 0, "Waiting 5.0s for X to not exist"), (1, 1, "Checking `Expect predicate`"), (1, 2, "Checking existence of `X`")]
        wait, look = where.pieces(attempt(steps, 1.2))
        self.assertEqual((wait.kind, wait.seconds, wait.text, wait.own), ("waiting", 1, "X to go", True))
        self.assertEqual(look.kind, "looks")

    def test_a_tap_keeps_what_belongs_to_it(self):
        steps = [(0, 0, 'Tap "a" Button'), (0, 1, "Wait for com.a.b to idle"), (1, 1, 'Find the "a" Button'),
                 (2, 0, "Application is configured to skip UI interruption handling"),
                 (2, 1, "Synthesize event"), (3, 1, "Wait for com.a.b to idle")]
        tap, = where.pieces(attempt(steps, 5))
        self.assertEqual((tap.kind, tap.seconds, tap.idle), ("taps", 5, 3))

    def test_an_activity_with_a_name_like_a_tap(self):
        self.assertEqual(kinds([(0, 0, "Tap the button and wait"), (1, 1, 'Tap "a" Button'), (3, 1, "Waiting 5.0s for X to exist")], 6),
                         {"the rest": 1, "taps": 2, "waiting": 3})
        self.assertEqual(kinds([(0, 0, "Open the settings"), (1, 1, 'Swipe up "a" Table')], 3), {"the rest": 1, "swipes": 2})


class Compare(unittest.TestCase):
    def test_luck_is_what_counting_every_split_gives(self):
        def far(a, b):
            return abs(sum((x > y) - (x < y) for x in a for y in b))
        for a, b in (([1, 2, 3], [4, 5, 6]), ([1, 2, 7, 4], [3, 5, 6, 8]), ([1, 9], [2, 3, 4, 5, 6])):
            every = [(s, [x for x in a + b if x not in s]) for s in itertools.combinations(a + b, len(a))]
            self.assertAlmostEqual(compare.luck(a, b), statistics.mean(far(s, rest) >= far(a, b) for s, rest in every))

    def test_verdicts(self):
        self.assertTrue(compare.verdict([10, 11, 12, 13], [5, 6, 7, 8]).startswith("FASTER by 5.0 s"))
        self.assertTrue(compare.verdict([5, 6, 7, 8], [10, 11, 12, 13]).startswith("SLOWER by 5.0 s"))
        self.assertTrue(compare.verdict([10, 11, 12], [5, 6, 7]).startswith("PROBABLY"))
        self.assertTrue(compare.verdict([10, 11, 12, 13], [9, 11.5, 12.5, 14]).startswith("NOT BIGGER"))
        self.assertTrue(compare.verdict([10] * 4, [10] * 4).startswith("NOT BIGGER"))
        self.assertTrue(compare.verdict([10], [5]).startswith("CAN'T SAY"))

    def test_runs_not_taken_in_turns_and_a_test_that_fails_after(self):
        before, after = (sorted(f"{side}/{n}" for n in os.listdir(f"{FIXTURES}/{side}")) for side in ("before", "after"))
        out = tool("compare", *before[:2], "--", *after[2:])[1]
        self.assertIn("not taken in turns", out)
        self.assertIn("testCoupon: before passed; after failed in 1 of 2", out)
        self.assertNotIn("not taken in turns", tool("compare", "before", "--", "after")[1])


class Benchmark(unittest.TestCase):
    def test_help_never_enters_the_project(self):
        out = subprocess.run(["/bin/bash", f"{ROOT}/bench/run.sh", "--help"], capture_output=True, text=True,
                             env={**os.environ, "PROJECT": "/no/such/project"})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("bench/run.sh [ROUNDS] [TEST...]", out.stdout)
        self.assertIn("28 minutes by default", out.stdout)

    def test_a_build_failure_does_not_reuse_the_previous_run_or_end_the_round(self):
        with tempfile.TemporaryDirectory(prefix="bench test ") as folder:
            root, project = Path(folder), Path(folder) / "own project"
            bench, bin_, package = (root / name for name in ("bench", "bin", "ios_slim"))
            for path in (project, bench, bin_, package):
                path.mkdir()
            for name in ("run.sh", "compare.py", "runs.py"):
                shutil.copy(f"{ROOT}/bench/{name}", bench)
            shutil.copy(f"{ROOT}/ios_slim/xclog.py", package)
            for name in ("sw_vers", "xcodebuild", "sysctl"):
                stub = bin_ / name
                stub.write_text("#!/bin/sh\nexit 0\n")
                stub.chmod(0o755)
            (package / "machine.py").write_text("reading = lambda: 'fake machine'\nline = lambda r: r + ' reading'\n")
            (bin_ / "ios-slim").write_text("""
from pathlib import Path
import json, sys

assert Path.cwd().name == "own project"
assert sys.argv[1:4] == ["test", "--lanes", "1"]
assert not any(arg.startswith("Demo") for arg in sys.argv[4:])
if sys.argv[4:] == ["--animations", "on", "--without", "session"]:
    sys.exit("fake build failed before creating a run folder")
runs = Path(".ios-slim/runs")
run = runs / f"20240301-100000-{100 + len(list(runs.glob('*')))}"
run.mkdir(parents=True)
(run / "result.json").write_text(json.dumps({"seconds": 1, "tests": {"T/C/t": {"state": "passed", "seconds": 1}}}))
""")
            out = subprocess.run(["/bin/bash", str(bench / "run.sh"), "1"], capture_output=True, text=True, timeout=15,
                                 env={**os.environ, "PROJECT": str(project), "PYTHON": sys.executable,
                                      "PATH": str(bin_) + os.pathsep + os.environ["PATH"]})
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
            result, = (bench / "results").iterdir()
            self.assertEqual(list((result / "unchanged").iterdir()), [])
            self.assertIn("fake build failed", (result / "1-unchanged.txt").read_text())
            self.assertIn("fake machine reading", (result / "runs.txt").read_text())
            self.assertIn("stock against still\nbefore: 1 run, after: 1 run, 1 tests passed in all of them", out.stdout)
            self.assertIn("| unchanged | 0 | 1 | - |", out.stdout)
            self.assertTrue(out.stdout.splitlines()[-1].startswith("| kit | 1 | 0 |"), out.stdout)


class Bugs(unittest.TestCase):
    def test_every_patch_fits_the_demo_and_says_what_should_fail(self):
        tests = set()
        for part in re.split(r"^final class ", (Path(ROOT) / "examples/Demo/UITests/BooksUITests.swift").read_text(), flags=re.M)[1:]:
            tests.update(f"{part.split(':')[0]}/{name}" for name in re.findall(r"func (test\w+)", part))
        patches = sorted((Path(ROOT) / "bench/bugs").glob("*.patch"))
        self.assertTrue(patches)
        for path in patches:
            with self.subTest(path.stem):
                first, _, diff = path.read_text().partition("\n")
                line = re.fullmatch(r"# .+; expected: (?:nothing|fails ((?:\w+/test\w+ ?)+))", first)
                self.assertTrue(line, first)
                expected = (line[1] or "").split()
                self.assertEqual(expected, sorted(tests.intersection(expected)))   # bugs.sh compares them in this order
                self.assertTrue(diff.startswith("diff --git a/examples/Demo/App/"))
                if expected:
                    self.assertNotIn("UITests.swift", diff, "a bug may change no test")
                out = subprocess.run(["git", "apply", "--check", str(path)], cwd=ROOT, capture_output=True, text=True)
                self.assertEqual(out.returncode, 0, out.stderr)


if __name__ == "__main__":
    unittest.main()
