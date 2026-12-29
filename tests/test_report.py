import json, time
from xml.etree import ElementTree

from support import Command, ROOT, until


class TestReport(Command):
    def test_restart_before_the_first_test(self):
        _, out = self.finish(self.launch("host-crash", "UI"), 1)
        self.assertIn("unexpected exit", out)

    def test_a_test_cannot_print_its_siblings_pass(self):
        result, out = self.finish(self.launch("printed", "UI"), 1)
        self.assertNotIn("UI/Alpha/testTwo", result["tests"])
        self.assertIn("1 of the 2 tests of UI/Alpha", out)

    def test_a_stall_then_a_skip_is_no_recovery(self):
        _, out = self.finish(self.launch("stall-skip", "UI"), 1)
        self.assertIn("stalled", out)
        self.assertEqual(self.failures(), ["UI/Alpha/testTwo"])

    def test_a_trial_alone_does_not_suggest_an_empty_rerun(self):
        _, out = self.finish(self.launch("fail", "UI", "--without", "all"), 1)
        self.assertNotIn("ios-slim test --failed", out)
        self.assertIn("ios-slim test UI", out)

    def test_short_names_cannot_prove_which_tests_ran(self):
        for mode, args in (("same-short", ["Unit", "--repeat", "2"]), ("empty-swift", ["Unit", "UI"])):
            with self.subTest(mode=mode):
                (self.work / "built.json").unlink(missing_ok=True)
                _, out = self.finish(self.launch(mode, *args), 1)
                self.assertIn("couldn't read Xcode's result bundle", out)

    def test_rerun_command_quotes_the_plan(self):
        _, out = self.finish(self.launch("fail", "--plan", "My Plan", "UI"), 1)
        self.assertIn("ios-slim test --failed --plan 'My Plan'", out)

    def test_only_whole_classes_update_the_times(self):
        self.finish(self.launch("pass", "UI"))
        path, = (self.home / "times").glob("*.json")
        self.assertEqual(json.loads(path.read_text()), {"UI/Alpha": 2.0})
        for args in (("UI/Alpha/testOne",), ("UI", "--repeat", "2")):
            self.finish(self.launch("pass", *args))
            self.assertEqual(json.loads(path.read_text()), {"UI/Alpha": 2.0})

    def test_failure_then_only_failed_without_rebuilding(self):
        result, out = self.finish(self.launch("fail", "UI"), 1)
        self.assertIn("wrong total", out)
        self.assertEqual(result["tests"]["UI/Alpha/testTwo"]["state"], "failed")
        self.assertIn("1 passed, 1 failed", out)
        fixed, _ = self.finish(self.launch("pass", "--failed"))
        self.assertEqual(self.calls()[-1]["only"], ["UI/Alpha/testTwo"])
        self.assertEqual(list(fixed["tests"]), ["UI/Alpha/testTwo"])
        self.assertEqual((self.home / "builds").read_text().split(), ["built"])
        self.assertFalse((self.work / "failed").read_text())

    def test_crash_despite_clean_summary(self):
        result, out = self.finish(self.launch("crash", "UI"), 1)
        self.assertIn("FAILED UI/Alpha/testTwo (0.0 s)", out)
        self.assertIn("crashed", out)
        self.assertEqual(result["tests"]["UI/Alpha/testOne"]["state"], "passed")

    def test_a_target_of_which_nothing_ran(self):
        _, out = self.finish(self.launch("pass"), 1)
        self.assertIn("PROBLEM no such test, or it never ran: Unit", out)
        for scenario in ("empty", "empty-named"):   # it was there, and has no tests
            self.finish(self.launch(scenario))
        (self.work / "failed").write_text("UI/Alpha/testOne\nUnit\n")
        (self.work / "built.json").unlink()   # or it goes on with the last one's targets
        self.finish(self.launch("absent", "--failed"), 1)
        self.assertEqual(self.failures(), ["Unit"])

    def test_each_configuration_of_the_plan_is_a_round(self):
        self.finish(self.launch("german", "UI"))
        self.finish(self.launch("german", "UI", "--repeat", "2"))
        for scenario in ("german-skips", "german-off"):   # as the configuration says
            (self.work / "built.json").unlink()
            self.finish(self.launch(scenario, "UI"))
        (self.work / "built.json").unlink()
        for args in ((), ("--repeat", "2")):   # the German one skips a test once, and doesn't repeat that
            _, out = self.finish(self.launch("german-disabled", "UI/Alpha/testTwo", *args))
            self.assertIn("1 passed, 0 failed, 0 skipped", out)
        (self.work / "built.json").unlink()
        _, out = self.finish(self.launch("german-less", "UI"), 1)
        self.assertIn("PROBLEM ran fewer than the 2 rounds asked for: UI/Alpha/testTwo 1 "
                      "(each configuration of the test plan is one)\n", out)
        _, out = self.finish(self.launch("german-less", "UI", "--repeat", "2"), 1)
        self.assertIn("fewer than the 4 rounds asked for: UI/Alpha/testTwo 2 (", out)

    def test_a_failure_stays_on_record_until_every_round_passed(self):
        self.work.mkdir()
        (self.work / "failed").write_text("UI/Alpha/testOne\n")
        p = self.launch("rounds", "--failed", "--repeat", "2")
        until((self.home / "inside").exists)
        time.sleep(.2)
        p.terminate()
        self.ends(p, 143, ".*")
        self.assertEqual(self.failures(), ["UI/Alpha/testOne"])
        self.finish(self.launch("pass", "--failed", "--repeat", "2"))
        self.assertEqual(self.failures(), [])

    def test_failed_build_process_with_only_passing_tests(self):
        _, out = self.finish(self.launch("exit", "UI"), 1)
        self.assertIn("2 passed, 0 failed", out)
        self.assertIn("xcodebuild ended with 65", out)

    def test_incomplete_class(self):
        _, out = self.finish(self.launch("partial", "UI"), 1)
        self.assertIn("2 of the 3 tests of UI/Alpha", out)

    def test_unclaimed_class(self):
        _, out = self.finish(self.launch("missing", "UI"), 1)
        self.assertIn("0 of the 1 tests of UI/Beta", out)

    def test_missing_method_even_when_sibling_passes(self):
        _, out = self.finish(self.launch("pass", "UI/Alpha/testOne", "UI/Alpha/testMissing"), 1)
        self.assertIn("no such test, or it never ran: UI/Alpha/testMissing", out)

    def test_nothing_but_skipped_tests_is_no_pass(self):
        _, out = self.finish(self.launch("skips", "UI"), 1)
        self.assertIn("PROBLEM all 2 tests were skipped, so nothing was tested\n", out)
        _, out = self.finish(self.launch("skips-one", "UI"))
        self.assertIn("1 passed, 0 failed, 1 skipped", out)

    def test_repeat_reads_all_rounds_and_keeps_middle_failure(self):
        result, out = self.finish(self.launch("repeat", "--repeat", "3", "UI"), 1)
        test = result["tests"]["UI/Alpha/testTwo"]
        self.assertEqual((test["state"], test["seconds"], test["failures"], test["rounds"]), ("failed", 6, 1, 3))
        self.assertIn("FAILED UI/Alpha/testTwo failed 1 of 3\n", out)
        self.assertIn("; 1 of all 6 rounds failed\n", out)

    def test_junit_file_has_every_test_and_the_error(self):
        self.finish(self.launch("fail", "UI"), 1)
        path, = (self.work / "runs").glob("*/junit.xml")
        suite = ElementTree.parse(path).getroot()
        self.assertEqual((suite.get("tests"), suite.get("failures"), suite.get("skipped")), ("2", "1", "0"))
        failed, = suite.findall("testcase[failure]")
        self.assertEqual((failed.get("classname"), failed.get("name")), ("UI.Alpha", "testTwo"))
        self.assertIn("wrong total", failed.find("failure").get("message"))

    def test_junit_file_shows_what_is_no_tests_fault(self):
        self.finish(self.launch("exit", "UI"), 1)
        path, = (self.work / "runs").glob("*/junit.xml")
        suite = ElementTree.parse(path).getroot()
        self.assertEqual((suite.get("tests"), suite.get("failures")), ("3", "1"))
        self.assertIn("ended with 65", suite.find("testcase[failure]/failure").get("message"))

    def test_each_plan_has_its_own_failures(self):
        self.finish(self.launch("fail", "--plan", "Fast", "UI"), 1)
        self.ends(self.launch("pass", "--plan", "Full", "--failed"), 2,
                  r"not run \(no failures on record here; run the classes you changed, or everything\)")
        self.finish(self.launch("pass", "--plan", "Fast", "--failed"))

    def test_repeat_cannot_erase_a_crash(self):
        self.finish(self.launch("restart", "--repeat", "2", "UI"), 1)

    def test_swift_unit_cannot_cover_a_missing_ui_method(self):
        self.finish(self.launch("mixed", "Unit", "UI/Alpha/testOne", "UI/Alpha/testMissing"), 1)

    def test_what_does_not_fit_is_reported_and_is_no_failure(self):
        old = self.home / "scratch" / "first" / "unfit"
        old.parent.mkdir(parents=True)
        old.write_text("another run's\n")
        result, out = self.finish(self.launch("unfit", "UI"))
        self.assertIn("\nthese speedups don't fit this Xcode or iOS and were left out: hitPoint: (v16, not v24), sendEvent:. "
                      "Please report it: https://github.com/ez-gz/ios-slim/issues\n", out)
        self.assertEqual(result["unfit"], ["hitPoint: (v16, not v24)", "sendEvent:"])
        result, out = self.finish(self.launch("pass", "UI"))
        self.assertNotIn("left out", out)
        self.assertTrue((self.project / ".ios-slim/shares").read_text())

    def test_fewer_rounds_than_asked_for(self):
        result, out = self.finish(self.launch("fewer", "--repeat", "3", "UI"), 1)
        self.assertIn("PROBLEM ran fewer than the 3 rounds asked for: UI/Alpha/testTwo 2\n", out)
        self.finish(self.launch("skips-once", "--repeat", "3", "UI"))   # as Swift Testing does

    def test_a_missing_xctest_in_a_bundle_with_both_kinds(self):
        (self.home / "release").touch()
        _, out = self.finish(self.launch("swiftui", "UI/Alpha/testOne", "UI/Alpha/testMissing"), 1)
        self.assertIn("never ran: UI/Alpha/testMissing", out)

    def test_an_absent_swift_class_beside_a_target_with_both_kinds(self):
        (self.home / "release").touch()
        _, out = self.finish(self.launch("both", "UI", "Unit/Missing"), 1)
        self.assertIn("never ran: Unit/Missing", out)

    def test_lost_taps_are_named(self):
        result, out = self.finish(self.launch("lost", "UI"))
        self.assertIn('UI/Alpha/testOne: made again: "Save" Button, lost: nothing was listening', out)
        self.assertEqual(len(result["lost"]), 1)

    def test_a_swift_test_counts_only_by_its_whole_name(self):
        self.work.mkdir()
        (self.work / "failed").write_text("Unit/A/holds()\nUnit/B/holds()\n")
        _, out = self.finish(self.launch("namesakes", "--failed"), 1)
        self.assertRegex(out, r"PROBLEM couldn't read Xcode's result bundle \(ValueError\).*: ios-slim test Unit\. Please")
        self.assertEqual(self.failures(), ["Unit/A/holds()", "Unit/B/holds()"])
        _, out = self.finish(self.launch("namesakes", "Unit"))
        self.assertIn("The result still counts", out)

    def test_swift_tests_by_their_whole_names(self):
        self.tool("xcrun", 'while [ "$1" != --path ]; do shift; done; /bin/cat "$2/tests.json"')
        result, out = self.finish(self.launch("swift", "Unit/Shelf", "Unit/Nope"), 1)
        states = {n: t["state"] for n, t in result["tests"].items()}
        self.assertEqual(states, {"Unit/Shelf/holds()": "passed", "Unit/Shelf/breaks()": "failed"}, out)
        self.assertIn("never ran: Unit/Nope (Swift Testing's names end in", out)
        self.assertEqual(out.count("\nfailed: "), 1, out)   # said once, though it got a longer name
        self.finish(self.launch("swift", "--failed"), 1)
        self.assertEqual(self.calls()[-1]["only"], ["Unit/Shelf/breaks()"])

    def test_an_absent_swift_target(self):
        _, out = self.finish(self.launch("absent", "Unit", "UI"), 1)
        self.assertIn("never ran: Unit", out)

    def test_a_passing_run_says_little(self):
        _, out = self.finish(self.launch("pass", "UI"))
        self.assertRegex(out, r"\Abuilding: \.ios-slim/build\.log has the output\nbuild: \d+ s\n"
                              r"run: \.ios-slim/runs/\S+ \(scheme Sample\)\nlane 1: ready at \d+ s\n\n"
                              r"2 passed, 0 failed, 0 skipped in .*\nRESULT: passed\n\Z")

    def test_a_stopped_run_leaves_what_failed_and_what_was_running(self):
        for stop, code in (("terminate", 143), ("kill", -9)):
            with self.subTest(stop):
                p = self.launch("endless", "UI", lanes=2)
                until(lambda: (self.work / "failed").exists() and len(self.failures()) == 2)
                getattr(p, stop)()
                if stop == "terminate":
                    self.assertIn("until then: 0 passed, 1 failed", self.ends(p, code, r"not finished \(stopped by a signal\)"))
                p.wait(timeout=60)
                self.assertEqual(self.failures(), ["UI/Alpha/testOne", "UI/Alpha/testTwo"])
                result, _ = self.finish(self.launch("pass", "--failed", lanes=2))
                self.assertEqual(len(result["tests"]), 2)
                (self.work / "failed").unlink()

    def test_a_stopped_run_forgets_none_it_had_not_come_to(self):
        self.work.mkdir()
        (self.work / "failed").write_text("UI/Alpha/testTwo\nUI/Beta/testOne\n")
        p = self.launch("endless", "--failed")
        until(lambda: (self.home / "calls").exists())
        time.sleep(.3)
        p.terminate()
        self.ends(p, 143, ".*")
        self.assertEqual(self.failures(), ["UI/Alpha/testTwo", "UI/Beta/testOne"])

    def test_only_failed_with_nothing_on_record(self):
        self.ends(self.launch("pass", "--failed"), 2, r"not run \(no failures on record here; run .*\)")
        self.finish(self.launch("pass", "UI"))
        self.ends(self.launch("pass", "--failed"), 2,
                  r"not run \(no failures on record here: the last complete run with the project's own settings passed; run .*\)")
        self.finish(self.launch("exit", "UI"), 1)
        self.ends(self.launch("pass", "--failed"), 2, r"not run \(no failures on record here; run .*\)")

    def test_a_trial_changes_nothing_for_failed(self):
        trials = (("--without", "waits"), ("--without", "all,slim"), ("--animations", "off"))
        self.finish(self.launch("pass", "UI"))
        for trial in trials:
            _, out = self.finish(self.launch("fail", "UI", *trial), 1)
            self.assertIn("\na trial, not with the project's own settings", out)
            self.assertNotIn("only those again", out)
        self.ends(self.launch("pass", "--failed"), 2, r"not run \(.*: the last complete run with .* passed; .*\)")
        self.finish(self.launch("fail", "UI"), 1)
        for trial in trials:
            self.finish(self.launch("pass", "--failed", *trial))
            self.assertEqual(self.failures(), ["UI/Alpha/testTwo"])
        _, out = self.finish(self.launch("pass", "--failed", "--without", "speed", "--animations", "on"))   # as the project has it
        self.assertEqual((self.failures(), "a trial" in out), ([], False))

    def test_how_many_tests_started_over(self):
        _, out = self.finish(self.launch("over", "UI"))
        self.assertIn("\nstarted over instead of launching: 1 of 2 UI tests\n", out)
        _, out = self.finish(self.launch("not-over", "UI"))
        self.assertRegex(out, r"\nstarted over instead of launching: 0 of 2 UI tests\. "
                              r"""For 1 the app didn't manage to: search \S+/lane-\*\.log for "didn't start over"\n""")
        said = (ROOT / "inject/runner/Session.swift").read_text()
        for line in ("the app started over", "the app didn't start over"):
            self.assertIn(f'print("ios-slim: {line}', said)

    def test_how_far_it_is_after_a_minute_without_a_word(self):
        self.settings(timeout=3)
        _, out = self.finish(self.launch("talks", "UI", QUIET=".2"), 1)
        self.assertRegex(out, r"\nrunning: 2 passed, 0 failed, \d s\n")

    def test_the_details_of_ten_failures_are_enough(self):
        _, out = self.finish(self.launch("many", "UI"), 1)
        self.assertEqual((out.count("\nfailed: "), out.count("\nFAILED ")), (12, 10))
        self.assertRegex(out, r"\n… and 2 more, all in \.ios-slim/runs/\S+/result\.json\n")
