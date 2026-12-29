from unittest.mock import patch

from ios_slim import lane
from support import Command, ROOT, Sandbox


class TestLane(Command):
    def test_a_nested_swift_suite_is_not_an_xctest_method(self):
        self.tool("xcrun", 'while [ "$1" != --path ]; do shift; done; /bin/cat "$2/tests.json"')
        result, _ = self.finish(self.launch("nested", "Unit/Shelf/Inner"))
        self.assertEqual(list(result["tests"]), ["Unit/Shelf/Inner/holds()"])

    def test_a_deployment_target_error_says_how_to_get_a_newer_runtime(self):
        _, out = self.finish(self.launch("deployment", "UI"), 1)
        self.assertIn("deployment target", out)
        self.assertIn("-downloadPlatform iOS", out)

    def test_stall_retries_only_unfinished_and_names_it(self):
        result, out = self.finish(self.launch("stall", "UI"))
        self.assertEqual([c["skip"] for c in self.calls()], [[], ["UI/Alpha/testOne"]])
        self.assertEqual(result["retried"], ["UI/Alpha/testTwo"])
        self.assertIn("passed the second time: UI/Alpha/testTwo", out)
        self.assertEqual(result["tests"]["UI/Alpha/testTwo"]["state"], "passed")

    def test_a_failure_after_a_stall_is_no_pass(self):
        _, out = self.finish(self.launch("stall-fail", "UI"), 1)
        self.assertIn("FAILED UI/Alpha/testTwo", out)
        self.assertNotIn("passed the second time", out)

    def test_second_stall_fails(self):
        result, out = self.finish(self.launch("twice", "UI"), 1)
        self.assertEqual(result["tests"]["UI/Alpha/testTwo"]["state"], "failed")
        self.assertIn("stalled twice", out)
        self.assertFalse(result["retried"])
        self.assertEqual(sum("UI/Alpha/testTwo" not in c["skip"] for c in self.calls()), 2)

    def test_a_stall_is_final_with_several_configurations(self):
        _, out = self.finish(self.launch("configurations", "UI"), 1)
        self.assertEqual(len(self.calls()), 1)   # another try would leave out testOne in the second configuration too
        self.assertIn("FAILED UI/Alpha/testTwo", out)

    def test_the_time_limit_counts_after_the_last_test_too(self):
        self.settings(timeout=1)
        _, out = self.finish(self.launch("talks", "UI"), 1)
        self.assertIn("stopped after 1 s", out)

    def test_an_app_gets_two_thirds_of_silence_to_go_idle(self):
        for silence, retried in ((30, ["UI/Alpha/testTwo"]), (60, [])):   # it took 25 s
            self.settings(silence=silence)
            result, _ = self.finish(self.launch("slow-idle", "UI"))
            self.assertEqual(result["retried"], retried)

    def test_a_silent_swift_test_is_a_stall(self):
        self.settings(allowance=1)
        result, out = self.finish(self.launch("quiet", "UI"), 1)
        self.assertEqual(result["tests"]["buy()"]["state"], "failed")
        self.assertIn("stalled: the test runner said nothing", out)
        self.assertEqual(len(self.calls()), 1)   # nothing to leave out by name, so not again

    def test_a_failed_banner_without_a_failed_test_fails(self):
        _, out = self.finish(self.launch("banner", "UI"), 1)
        self.assertIn("xcodebuild says FAILED, though no test failed", out)

    def test_a_failed_banner_that_comes_while_it_is_stopped_counts(self):
        _, out = self.finish(self.launch("late-banner", "UI"), 1)
        self.assertIn("xcodebuild says FAILED, though no test failed", out)

    def test_a_stall_does_not_erase_a_failed_assertion(self):
        result, _ = self.finish(self.launch("asserted", "UI"), 1)
        self.assertEqual(result["tests"]["UI/Alpha/testTwo"]["state"], "failed")
        self.assertIn("wrong total", result["tests"]["UI/Alpha/testTwo"]["errors"][0])

    def test_a_stall_ends_a_repeated_run(self):
        self.finish(self.launch("stall", "--repeat", "3", "UI"), 1)
        self.assertEqual(len(self.calls()), 1)   # another try would leave out testOne's other rounds

    def test_the_simulator_is_given_back_after_xcodebuild_has_ended(self):
        _, out = self.finish(self.launch("wait-fails", "UI"), 1)
        self.assertIn("lane 1: OSError", out)
        self.assertEqual((self.home / "terminated").read_text(), "still lent")

    def test_swift_waits_for_names_only_when_needed(self):
        self.tool("xcrun", 'while [ "$1" != --path ]; do shift; done; /bin/cat "$2/tests.json"')
        result, out = self.finish(self.launch("late-result", "Unit"))
        self.assertEqual(list(result["tests"]), ["holds()"])
        self.assertNotIn("couldn't check", out)   # xcodebuild was cut off, so there is no bundle, and nobody needs it
        result, _ = self.finish(self.launch("late-result", "Unit/Shelf"))
        self.assertEqual(list(result["tests"]), ["Unit/Shelf/holds()"])

    def test_xctest_cannot_speak_for_swift_testing_in_each_configuration(self):
        _, out = self.finish(self.launch("german-mixed", "Unit"), 1)
        self.assertIn("PROBLEM couldn't read Xcode's result bundle", out)

    def test_swift_without_a_tests_section(self):
        self.finish(self.launch("old-swift", "Unit"))

    def test_an_xcodebuild_that_does_not_start_is_not_tried_for_ever(self):
        _, out = self.finish(self.launch("no-start", "UI"), 1)
        self.assertIn("PROBLEM lane 1: OSError: no more processes", out)

    def test_the_picture_of_a_stall_is_named(self):
        self.tool("xcrun", """[ "$2" = io ] && : > "$5"; echo '{"devices":{}}'""")
        _, out = self.finish(self.launch("twice", "UI"), 1)
        path = r"/\S+/failures/stall-UI\.Alpha\.testTwo\.png"
        self.assertRegex(out, rf"stalled: UI/Alpha/testTwo \(.*\); trying it once more\. Picture: {path}\n")
        self.assertRegex(out, rf"FAILED UI/Alpha/testTwo .*\n  stalled twice.*\n  on the screen then: {path}\n")

    def test_only_an_xcode_that_knows_it_is_told_not_to_diagnose(self):
        for version, args, told in (("15.4", (), False), ("16.0", (), True), ("27.3", ("--without", "all"), False)):
            with self.subTest(version):
                self.tool("xcodebuild", f'[ "$1" = -version ] || exit 2; echo Xcode {version}; echo Build version 1')
                self.finish(self.launch("pass", "UI", *args))
                self.assertEqual("-collect-test-diagnostics" in self.calls()[-1]["args"], told)


class Parts(Sandbox):
    def test_slim_is_a_part(self):
        for without, slim in (([], True), (["all"], True), (["slim"], False)):
            with patch.object(lane.slim, "boot") as boot:
                lane.boot("id", {"keep": [], "without": without}, print)
            self.assertEqual(boot.call_args[1]["slim"], slim)

    def test_each_test_has_files_of_its_own(self):
        names = "UI/Größe/testログイン", "UI/Größe/test検索", "UI/A/test_A", "UI/A/test__A", "UI/A/test_A_", "UI/A_test/testA", "UI/A/test_testA"
        self.assertEqual([lane.file_name(name) for name in names], [name.replace("/", ".") for name in names])
        self.assertEqual(lane.file_name("-[UI.A test_A_]"), "UI.A.test_A_")   # as XCTest says it
        self.assertIn(r'"[^A-Za-z0-9_\\u0080-\\U0010FFFF]+", with: "."', (ROOT / "inject/runner/Suites.swift").read_text())
