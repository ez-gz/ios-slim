import json, os, plistlib, re, select, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

from ios_slim import queue, runner
from support import ROOT, Sandbox, mac, until


@mac
class TestCommand(Sandbox):
    def setUp(self):
        super().setUp()
        self.work = self.project / ".ios-slim"
        self.settings(project="Sample.xcodeproj", scheme="Sample", without=["speed"], timeout=6)
        (self.bin / "machine.py").write_text("raise SystemExit(1)\n")   # 0 says that it stopped the run
        self.tool("git", "exit 1")
        self.tool("caffeinate", "exit 0")
        self.tool("xcrun", """echo '{"devices":{}}'""")
        self.tool("xcodebuild", '[ "$1" = -version ] || exit 2; echo Fake')

    def settings(self, **more):
        path = self.project / ".ios-slim.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), **more}))

    def launch(self, scenario, *args, lanes=1, **env):
        return self.start(ROOT / "tests" / "fake_xcodebuild.py", "test", "--lanes", str(lanes), *args,
                          SCENARIO=scenario, PYTHONPATH=str(ROOT), **env)

    def ends(self, p, code, line):
        """The exit code and the whole last line, a regular expression. All it said."""
        out, _ = p.communicate(timeout=10)
        self.assertEqual(p.returncode, code, out)
        self.assertRegex(out.splitlines()[-1], f"^RESULT: {line}$")
        self.assertEqual(out.count("RESULT: "), 1, out)
        return out

    def finish(self, p, code=0):
        out = self.ends(p, code, "failed" if code else "passed")
        folder, = (self.work / "runs").glob(f"*-{p.pid}")
        result = json.loads((folder / "result.json").read_text())
        self.assertEqual(result["ok"], code == 0, out)
        return result, out

    def failures(self):
        return (self.work / "failed").read_text().split()

    def calls(self):
        return [json.loads(line) for line in (self.home / "calls").read_text().splitlines()]

    def test_pass_and_lane_hook(self):
        settings = self.project / ".ios-slim.json"
        hook = 'echo "LANE=$IOS_SLIM_LANE:$SIM_UDID" >> "$IOS_SLIM_ENV"'
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), lane={"up": hook})))
        result, out = self.finish(self.launch("pass", "UI"))
        self.assertIn("2 passed, 0 failed", out)
        self.assertEqual(set(result["tests"]), {"UI/Alpha/testOne", "UI/Alpha/testTwo"})
        ui = self.calls()[0]["data"]["UI"]
        for key in ("EnvironmentVariables", "TestingEnvironmentVariables", "UITargetAppEnvironmentVariables"):
            self.assertEqual(ui[key]["LANE"], "1:first")
        self.assertTrue(ui["TestingEnvironmentVariables"]["DYLD_INSERT_LIBRARIES"].endswith("libios-slim-runner.dylib:/existing"))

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

    def test_stall_retries_only_unfinished_and_names_it(self):
        result, out = self.finish(self.launch("stall", "UI"))
        self.assertEqual([c["skip"] for c in self.calls()], [[], ["UI/Alpha/testOne"]])
        self.assertEqual(result["retried"], ["UI/Alpha/testTwo"])
        self.assertIn("passed the second time: UI/Alpha/testTwo", out)
        self.assertEqual(result["tests"]["UI/Alpha/testTwo"]["state"], "passed")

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

    def test_stock_run_uses_unmodified_settings_and_one_lane(self):
        p = self.launch("stock", "--without", "all", lanes=2)
        until((self.home / "inside").exists)
        with queue.locked() as (state, _):
            job, = state["jobs"].values()
            self.assertEqual(job["want"], 1)
            self.assertEqual(len(state["lanes"]), 1)
        (self.home / "release").touch()
        result, _ = self.finish(p)
        self.assertEqual(result["lanes"], 1)
        call, = self.calls()
        original, = (self.work / "build").rglob("*.xctestrun")
        self.assertEqual(call["data"], plistlib.loads(original.read_bytes()))

    def test_multiple_plans_require_a_choice(self):
        self.ends(self.launch("plans"), 2, r'not run \(.*2 test plans \(Fast, Full\).*--plan NAME.*"plan".*\)')
        self.assertFalse((self.home / "calls").exists())

    def test_prepare_makes_the_project_of_a_new_checkout(self):
        (self.project / ".ios-slim.json").write_text(json.dumps(dict(scheme="Sample", prepare="/bin/mkdir Sample.xcodeproj", without=["speed"])))
        self.finish(self.launch("pass", "UI"))
        made = self.project / "Sample.xcodeproj"
        self.assertTrue(made.is_dir())
        made.rmdir()   # git needn't know of it
        self.finish(self.launch("pass", "UI"))
        self.assertTrue(made.is_dir())

    def test_another_prepare_means_a_build(self):
        for command in ("/usr/bin/true", "/usr/bin/true again"):
            self.settings(prepare=command)
            self.finish(self.launch("pass", "UI"))
        self.assertEqual((self.home / "builds").read_text().split(), ["built"] * 2)

    def test_junit_file_has_every_test_and_the_error(self):
        self.finish(self.launch("fail", "UI"), 1)
        path, = (self.work / "runs").glob("*/junit.xml")
        suite = ElementTree.parse(path).getroot()
        self.assertEqual((suite.get("tests"), suite.get("failures"), suite.get("skipped")), ("2", "1", "0"))
        failed, = suite.findall("testcase[failure]")
        self.assertEqual((failed.get("classname"), failed.get("name")), ("UI.Alpha", "testTwo"))
        self.assertIn("wrong total", failed.find("failure").get("message"))

    def test_what_the_project_skips_runs_when_it_is_named(self):
        settings = self.project / ".ios-slim.json"
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), skip=["UI/Alpha/testTwo"])))
        result, _ = self.finish(self.launch("pass", "UI"))
        self.assertEqual(list(result["tests"]), ["UI/Alpha/testOne"])
        result, _ = self.finish(self.launch("pass", "UI/Alpha/testTwo"))
        self.assertEqual(list(result["tests"]), ["UI/Alpha/testTwo"])

    def test_junit_file_shows_what_is_no_tests_fault(self):
        self.finish(self.launch("exit", "UI"), 1)
        path, = (self.work / "runs").glob("*/junit.xml")
        suite = ElementTree.parse(path).getroot()
        self.assertEqual((suite.get("tests"), suite.get("failures")), ("3", "1"))
        self.assertIn("ended with 65", suite.find("testcase[failure]/failure").get("message"))

    def test_the_time_limit_counts_after_the_last_test_too(self):
        settings = self.project / ".ios-slim.json"
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), timeout=1)))
        _, out = self.finish(self.launch("talks", "UI"), 1)
        self.assertIn("stopped after 1 s", out)

    def test_each_plan_has_its_own_failures(self):
        self.finish(self.launch("fail", "--plan", "Fast", "UI"), 1)
        self.ends(self.launch("pass", "--plan", "Full", "--failed"), 2, r"not run \(no failures on record here; run the classes you changed, or everything\)")
        self.finish(self.launch("pass", "--plan", "Fast", "--failed"))

    def test_two_runs_in_one_folder_take_turns(self):
        first = self.launch("hold", "UI")
        until((self.home / "inside").exists)
        second = self.launch("pass", "UI")
        self.assertTrue(select.select([second.stdout], [], [], 4)[0])
        self.assertRegex(second.stdout.readline(), rf"another run in this folder is going \(pid {first.pid}, for \d+ s\); .*your own earlier run, stop this one")
        self.assertFalse(select.select([second.stdout], [], [], .2)[0], "second run did not wait")
        self.assertEqual(len(self.calls()), 1)
        (self.home / "release").touch()
        self.finish(first)
        self.finish(second)
        self.assertEqual(len(self.calls()), 2)

    def test_two_lanes_share_then_yield_at_a_class_boundary(self):
        p = self.launch("share", "UI/Gamma", "UI/Beta", "UI/Alpha", lanes=2)
        for worker in "12":
            until((self.home / ("running-" + worker)).exists)
        folder, = (self.work / "runs").iterdir()
        classes = folder / "classes"
        self.assertEqual((classes / "order").read_text().split(), ["UI/Alpha", "UI/Beta", "UI/Gamma"])
        os.environ["IOS_SLIM_SESSION"] = "two"
        other = queue.join(os.getpid(), 1, "small")
        requests = list(classes.glob("yield-*"))
        self.assertEqual(len(requests), 1, "the waiting session must get one yield request")
        self.assertIsNone(queue.wait(other, stop=lambda: True))
        (self.home / "finish-2").touch()
        until(lambda: not requests[0].exists())
        until(lambda: queue.wait(other, stop=lambda: True) == ("2", "second"))
        self.assertIsNone(p.poll(), "the second session waited for the whole suite")
        self.assertIn("ios-slim: gave way", (folder / "lane-2.log").read_text())
        (self.home / "finish-1").touch()
        result, out = self.finish(p)
        self.assertEqual(result["lanes"], 2, out)
        self.assertCountEqual([c["device"] for c in self.calls()], ["id=first", "id=second"])
        self.assertEqual({f.name: f.read_text() for f in (classes / "taken").iterdir()},
                         {"UI.Alpha": "1", "UI.Beta": "2", "UI.Gamma": "1"})
        logs = "".join(f.read_text() for f in folder.glob("lane-*.log"))
        self.assertEqual(logs.count("started."), 4)
        self.assertEqual(len(result["tests"]), 4)

    def test_classes_that_are_said_after_the_unit_tests_get_a_second_lane(self):
        times = self.home / "times" / (runner.project_key(str(self.project)) + ".json")
        times.parent.mkdir()
        times.write_text('{"UI/Alpha": 1}')   # somebody ran one class
        result, _ = self.finish(self.launch("late", lanes=0))
        self.assertEqual((result["lanes"], len(result["tests"])), (2, 8))

    def test_repeat_cannot_erase_a_crash(self):
        self.finish(self.launch("restart", "--repeat", "2", "UI"), 1)

    def test_swift_unit_cannot_cover_a_missing_ui_method(self):
        self.finish(self.launch("mixed", "Unit", "UI/Alpha/testOne", "UI/Alpha/testMissing"), 1)

    def test_one_lane_runs_everything_if_classes_cannot_be_shared(self):
        (self.home / "release").touch()
        result, _ = self.finish(self.launch("unshared", "Unit", "UI", lanes=2))
        self.assertEqual({n: t["state"] for n, t in result["tests"].items()},
                         {"UI/Alpha/testOne": "passed", "UI/Alpha/testTwo": "passed", "unit()": "passed"})
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(result["unfit"], [])

    def test_no_second_lane_if_the_library_never_speaks(self):
        result, out = self.finish(self.launch("silent", "UI/Alpha/testOne", "UI/Alpha/testTwo", lanes=2))
        self.assertEqual((len(self.calls()), result["lanes"]), (1, 1))
        self.assertFalse((self.project / ".ios-slim/shares").exists())   # the next run waits again
        self.assertIn("left out: all in the test runner (it didn't load the library)", out)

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

    def test_a_target_whose_product_has_another_name(self):
        result, _ = self.finish(self.launch("renamed", "UI"))
        self.assertEqual(list(result["tests"]), ["Renamed/Alpha/testOne", "Renamed/Alpha/testTwo"])
        (self.work / "failed").write_text("Renamed/Alpha/testTwo\n")
        self.settings(skip=["UI/Alpha/testOne"])
        for args in (["--failed"], ["UI/Alpha/testTwo"], ["Renamed"]):
            result, _ = self.finish(self.launch("renamed", *args))
            self.assertEqual(list(result["tests"]), ["Renamed/Alpha/testTwo"])
        self.assertEqual([(c["only"], c["skip"]) for c in self.calls()[1:]],
                         [(["UI/Alpha/testTwo"], ["UI/Alpha/testOne"])] * 2 + [(["UI"], ["UI/Alpha/testOne"])])

    def test_an_app_gets_two_thirds_of_silence_to_go_idle(self):
        for silence, retried in ((30, ["UI/Alpha/testTwo"]), (60, [])):   # it took 25 s
            self.settings(silence=silence)
            result, _ = self.finish(self.launch("slow-idle", "UI"))
            self.assertEqual(result["retried"], retried)

    def test_fewer_rounds_than_asked_for(self):
        result, out = self.finish(self.launch("fewer", "--repeat", "3", "UI"), 1)
        self.assertIn("PROBLEM ran fewer than the 3 rounds asked for: UI/Alpha/testTwo 2\n", out)

    def test_swift_testing_ui_tests_stay_on_one_lane(self):
        p = self.launch("swiftui", "UI", lanes=2)
        until((self.home / "inside").exists)
        with queue.locked() as (state, _):
            self.assertEqual([job["want"] for job in state["jobs"].values()], [1])
        (self.home / "release").touch()
        _, out = self.finish(p)
        self.assertIn("one simulator for all of it: UI has", out)

    def test_a_silent_swift_test_is_a_stall(self):
        settings = self.project / ".ios-slim.json"
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), allowance=1)))
        result, out = self.finish(self.launch("quiet", "UI"), 1)
        self.assertEqual(result["tests"]["buy()"]["state"], "failed")
        self.assertIn("stalled: the test runner said nothing", out)
        self.assertEqual(len(self.calls()), 1)   # nothing to leave out by name, so not again

    def test_waiting_for_a_simulator_is_not_the_runs_time(self):
        self.devices("only")
        other = queue.join(os.getpid(), 1, "somebody else's")
        self.assertEqual(queue.wait(other, stop=lambda: True), ("1", "only"))
        queue.ready(other, "1")
        settings = self.project / ".ios-slim.json"
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), timeout=1)))
        p = self.launch("pass", "UI")
        until(lambda: len(json.loads(Path(queue.STATE).read_text())["jobs"]) == 2)
        time.sleep(1.5)
        queue.done(other, 0)
        result, _ = self.finish(p)
        self.assertGreater(result["waited"], 1.4)
        self.assertLess(result["seconds"], 1)

    def test_a_failed_banner_without_a_failed_test_fails(self):
        _, out = self.finish(self.launch("banner", "UI"), 1)
        self.assertIn("xcodebuild says FAILED, though no test failed", out)

    def test_a_stall_does_not_erase_a_failed_assertion(self):
        result, _ = self.finish(self.launch("asserted", "UI"), 1)
        self.assertEqual(result["tests"]["UI/Alpha/testTwo"]["state"], "failed")
        self.assertIn("wrong total", result["tests"]["UI/Alpha/testTwo"]["errors"][0])

    def test_a_stall_ends_a_repeated_run(self):
        self.finish(self.launch("stall", "--repeat", "3", "UI"), 1)
        self.assertEqual(len(self.calls()), 1)   # another try would leave out testOne's other rounds

    def test_what_a_second_lane_saw_fail_stays_failed(self):
        (self.home / "release").touch()
        for how in ("unshared-fail", "unshared-error"):
            with self.subTest(how):
                result, _ = self.finish(self.launch(how, "Unit", "UI", lanes=2), 1)
                self.assertEqual(result["tests"]["UI/Alpha/testOne"]["state"], "failed")
                (self.home / "second-began").unlink()

    def test_a_failed_build_is_not_used_by_the_next_run(self):
        settings = self.project / ".ios-slim.json"
        good = json.loads(settings.read_text())
        self.finish(self.launch("pass", "UI"))
        settings.write_text(json.dumps(dict(good, build=["BROKEN=1"])))
        out = self.ends(self.launch("pass", "UI"), 1, r"failed \(build, \d+ s\)\. All of it: \.ios-slim/build\.log")
        self.assertIn("/Sample.swift:3: error: no such thing", out)
        settings.write_text(json.dumps(good))
        self.finish(self.launch("pass", "UI"))
        self.assertEqual((self.home / "builds").read_text().split(), ["built"] * 3)

    def test_the_simulator_is_given_back_after_xcodebuild_has_ended(self):
        _, out = self.finish(self.launch("wait-fails", "UI"), 1)
        self.assertIn("lane 1: OSError", out)
        self.assertEqual((self.home / "terminated").read_text(), "still lent")

    def test_part_of_a_swift_ui_target_stays_on_one_lane_too(self):
        p = self.launch("swiftui", "UI/Alpha", lanes=2)
        until((self.home / "inside").exists)
        with queue.locked() as (state, _):
            self.assertEqual([job["want"] for job in state["jobs"].values()], [1])
        (self.home / "release").touch()
        self.finish(p)

    def test_a_missing_xctest_in_a_bundle_with_both_kinds(self):
        (self.home / "release").touch()
        _, out = self.finish(self.launch("swiftui", "UI/Alpha/testOne", "UI/Alpha/testMissing"), 1)
        self.assertIn("never ran: UI/Alpha/testMissing", out)

    def test_an_absent_swift_class_beside_a_target_with_both_kinds(self):
        (self.home / "release").touch()
        _, out = self.finish(self.launch("both", "UI", "Unit/Missing"), 1)
        self.assertIn("never ran: Unit/Missing", out)

    def test_a_target_that_the_project_skips(self):
        settings = self.project / ".ios-slim.json"
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), skip=["Unit"])))
        self.finish(self.launch("pass"))
        self.finish(self.launch("pass", "UI", "Unit/Some/test"), 1)
        self.assertEqual([c["only"] for c in self.calls()], [["UI"], ["Unit/Some/test", "UI"]])

    def test_lost_taps_are_named(self):
        result, out = self.finish(self.launch("lost", "UI"))
        self.assertIn('UI/Alpha/testOne: made again: "Save" Button, lost: nothing was listening', out)
        self.assertEqual(len(result["lost"]), 1)

    def test_swift_waits_for_names_only_when_needed(self):
        self.tool("xcrun", 'while [ "$1" != --path ]; do shift; done; /bin/cat "$2/tests.json"')
        result, _ = self.finish(self.launch("late-result", "Unit"))
        self.assertEqual(list(result["tests"]), ["holds()"])
        result, _ = self.finish(self.launch("late-result", "Unit/Shelf"))
        self.assertEqual(list(result["tests"]), ["Unit/Shelf/holds()"])

    def test_swift_short_name_without_results(self):
        self.work.mkdir()
        (self.work / "failed").write_text("Unit/Shelf/holds()\n")
        _, out = self.finish(self.launch("late-result", "--failed"))
        self.assertIn("couldn't check", out)
        self.assertEqual(self.failures(), [])
        self.finish(self.launch("late-result", "Unit/Shelf"))
        _, out = self.finish(self.launch("late-result", "Unit/Shelf/missing()"), 1)
        self.assertIn("never ran: Unit/Shelf/missing()", out)

    def test_swift_without_a_tests_section(self):
        self.finish(self.launch("old-swift", "Unit"))

    def test_swift_tests_by_their_whole_names(self):
        self.tool("xcrun", 'while [ "$1" != --path ]; do shift; done; /bin/cat "$2/tests.json"')
        result, out = self.finish(self.launch("swift", "Unit/Shelf", "Unit/Nope"), 1)
        self.assertEqual({n: t["state"] for n, t in result["tests"].items()}, {"Unit/Shelf/holds()": "passed", "Unit/Shelf/breaks()": "failed"}, out)
        self.assertIn("never ran: Unit/Nope (Swift Testing's names end in", out)
        self.assertEqual(out.count("\nfailed: "), 1, out)   # said once, though it got a longer name
        self.finish(self.launch("swift", "--failed"), 1)
        self.assertEqual(self.calls()[-1]["only"], ["Unit/Shelf/breaks()"])

    def test_an_absent_swift_target(self):
        _, out = self.finish(self.launch("absent", "Unit", "UI"), 1)
        self.assertIn("never ran: Unit", out)

    def test_backwards_reaches_the_runner_or_the_run_fails(self):
        self.finish(self.launch("pass", "--backwards", "--share", "tests", "UI"))
        env = self.calls()[0]["data"]["UI"]["EnvironmentVariables"]
        self.assertEqual((env["IOS_SLIM_BACKWARDS"], env["IOS_SLIM_SHARE"]), ("1", "tests"))
        for scenario, target in (("unordered", "UI"), ("mixed", "Unit")):
            _, out = self.finish(self.launch(scenario, "--backwards", target), 1)
            self.assertIn("nothing ran backwards", out)

    def test_repeat_shares_whole_classes(self):
        self.finish(self.launch("pass", "--repeat", "2", "--share", "tests", "UI"))
        self.assertEqual(self.calls()[0]["data"]["UI"]["EnvironmentVariables"]["IOS_SLIM_SHARE"], "classes")

    # How a run ends

    def test_a_passing_run_says_little(self):
        _, out = self.finish(self.launch("pass", "UI"))
        self.assertRegex(out, r"\Abuilding: \.ios-slim/build\.log has the output\nbuild: \d+ s\nrun: \.ios-slim/runs/\S+ \(scheme Sample\)\nlane 1: ready at \d+ s\n\n"
                              r"2 passed, 0 failed, 0 skipped in .*\nRESULT: passed\n\Z")

    def test_the_plan_is_named_if_one_was_picked(self):
        _, out = self.finish(self.launch("pass", "UI", "--plan", "Fast"))
        self.assertRegex(out, r"\nrun: \S+ \(scheme Sample, plan Fast\)\n")

    def test_the_help_ends_with_where_the_settings_are(self):
        out, _ = self.launch("pass", "--help").communicate(timeout=10)
        self.assertRegex(out, rf"\.ios-slim\.json\..*\n{ROOT}/ios_slim/config\.py\n\Z")

    def test_all_of_it_is_on_stdout(self):
        self.settings(build=["BROKEN=1"])
        done = subprocess.run([sys.executable, ROOT / "tests" / "fake_xcodebuild.py", "test"], capture_output=True, text=True,
                              env={**os.environ, "SCENARIO": "pass", "PYTHONPATH": str(ROOT)})
        self.assertEqual((done.returncode, done.stderr), (1, ""))
        self.assertIn("no such thing", done.stdout)

    def test_wrong_settings_and_options_do_not_run(self):
        self.ends(self.launch("pass", "--nonsense"), 2, r"not run \(unrecognized arguments: --nonsense.*\)")
        self.ends(self.launch("pass", "Foo", "--failed"), 2, r"not run \(--failed picks the tests itself; leave out Foo.*\)")
        self.ends(self.launch("pass", "--without", "touch"), 2, r"not run \(no part called touch .*waits, taps, scroll, session, speed, slim and all.*\)")
        self.ends(self.launch("pass", "Nope"), 2, r"not run \(no test target Nope .*\)")
        self.settings(skip=["UI", "Unit"])
        self.ends(self.launch("pass"), 2, r"not run \(nothing to run: .*\)")
        self.settings(schem="Sample")
        self.ends(self.launch("pass"), 2, r"not run \(.*\bschem\b.*\)")
        self.assertFalse((self.home / "calls").exists())

    def test_no_project(self):
        (self.project / ".ios-slim.json").write_text("{}")
        self.ends(self.launch("pass"), 2, r"not run \(no .*\)")

    def test_a_sandbox(self):
        self.addCleanup(self.project.chmod, 0o700)
        self.project.chmod(0o500)
        out = self.ends(self.launch("pass"), 2, r"not run \(can't write .*sandbox.*\)")
        self.assertIn("Don't set IOS_SLIM_HOME", out)

    def test_a_scheme_without_tests(self):
        words = r'not run \(the scheme "Sample" has no tests to run; add a test target to its Test action, or name another scheme in \.ios-slim\.json: \{"scheme": "NAME"\}'
        self.ends(self.launch("no-tests"), 2, words + r"\)")   # xcodebuild doesn't say which there are
        self.tool("xcodebuild", """[ "$1" = -list ] || exec echo Fake; echo 'note: {"project": {"schemes": ["App", "Sample", "Kit"]}}' | /usr/bin/cut -c 7-""")
        self.ends(self.launch("no-tests"), 2, words + r"\. The others are App, Kit\)")

    def test_a_mistake_of_ours_shows_its_traceback(self):
        out = self.ends(self.launch("bug", "UI"), 2, r"not run \(a bug in ios-slim: tell the user, and use `--without all` meanwhile\. KeyError: .*\)")
        self.assertIn("Traceback", out)

    def test_no_runtime_is_said_before_the_build(self):
        (self.home / "config.json").write_text('{"off": 0}')
        self.tool("xcrun", """echo '{"devices":{}, "runtimes":[]}'""")
        self.ends(self.launch("pass"), 2, r"not run \(no iOS simulator runtime here has an iPhone\. .*-downloadPlatform iOS.*\)")
        self.assertFalse((self.home / "builds").exists())

    def test_what_prepare_said_is_shown_if_it_fails(self):
        self.settings(prepare="for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17; do echo line $i; done; exit 1")
        out = self.ends(self.launch("pass"), 2, r"not run \(`for .*` failed\. All of it: \.ios-slim/prepare\.log\)")
        self.assertEqual(out.splitlines()[0], "line 3")
        self.assertIn("line 1\n", (self.work / "prepare.log").read_text())

    THREE = r"""not run \(three simulators did not come up: fix what the lines above say\. If it isn't lane\.up, run "ios-slim doctor", and don't start again until it exits 0\.\)"""

    def test_three_simulators_that_do_not_boot(self):
        out = self.ends(self.launch("no-boot", "UI"), 2, self.THREE)
        self.assertEqual(out.count("did not come up: it did not boot"), 3)

    def test_a_lane_that_cannot_be_used_after_the_boot_counts_as_one(self):
        (self.home / "scratch").write_text("somebody's file")
        out = self.ends(self.launch("pass", "UI"), 2, self.THREE)
        self.assertEqual(len(re.findall("did not come up: .*/scratch is a link, a file", out)), 3)

    def test_an_xcodebuild_that_does_not_start_is_not_tried_for_ever(self):
        _, out = self.finish(self.launch("no-start", "UI"), 1)
        self.assertIn("PROBLEM lane 1: OSError: no more processes", out)

    def test_a_failed_lane_up_names_its_log(self):
        self.settings(lane={"up": "echo first; echo no database; exit 7"})
        out = self.ends(self.launch("pass", "UI"), 2, self.THREE)
        path, = set(re.findall(r"lane\.up failed \(exit code 7\): first\nno database\nAll of it: (\.ios-slim/runs/\S+/lane-1\.env\.log)\n", out))
        self.assertEqual((self.project / path).read_text(), "first\nno database\n")

    def test_a_lane_up_that_takes_too_long_is_named_too(self):
        run = SimpleNamespace(c={"lane": {"up": "echo waiting; /bin/sleep 9"}}, root=str(self.project), folder=str(self.project))
        with patch.object(runner, "SETUP", .5), self.assertRaisesRegex(RuntimeError, r"lane\.up failed \(it took longer than 0\.5 s\): waiting\nAll of it: lane-1\.env\.log"):
            runner.Run.lane_up(run, {"IOS_SLIM_LANE": "1"})

    def test_only_built(self):
        self.ends(self.launch("no-ui", "--build"), 0, r"built \(no test was run\)")
        self.assertFalse((self.home / "libraries").exists(), "nothing here loads them")

    def test_a_signal_while_a_simulator_boots(self):
        p = self.launch("slow-boot", "UI")
        until((self.home / "inside").exists)
        p.terminate()
        self.ends(p, 143, r"not finished \(stopped by a signal\)")

    def test_a_run_that_the_guard_stopped_says_where_the_reason_is(self):
        (self.bin / "machine.py").write_text("import os, sys, time\nwhile not os.path.exists(os.environ['HOME'] + '/inside'): time.sleep(.01)\n"
                                             "print('stopped this run to protect the Mac', flush=True)\nos.kill(int(sys.argv[2]), 15)\n")
        out = self.ends(self.launch("hold", "UI"), 143, r"not finished \(stopped by a signal; the reason is above\)")
        self.assertIn("to protect the Mac", out)

    def test_linked_folders_and_what_is_not_ours_stay(self):
        ours, theirs = [f"20240101-0000{i:02}-7" for i in range(12)], ["00-notes", "20240101"]
        for name in ours + theirs:
            (self.base / "elsewhere" / "runs" / name).mkdir(parents=True)
        for link, to in ((self.work, self.base / "elsewhere"), (self.work / "runs", self.base / "elsewhere" / "runs")):
            with self.subTest(link.name):
                link.parent.mkdir(exist_ok=True)
                link.symlink_to(to)
                self.ends(self.launch("pass", "UI"), 2, rf"not run \({link.relative_to(self.project)} is a symbolic link.*Remove the link.*\)")
                self.assertEqual(len(list((self.base / "elsewhere" / "runs").iterdir())), 14)
                link.unlink()
        (self.base / "elsewhere" / "runs").rename(self.work / "runs")
        self.finish(self.launch("pass", "UI"))
        left = sorted(p.name for p in (self.work / "runs").iterdir())
        self.assertEqual(left[:-1], sorted(ours[-9:] + theirs))

    # What a run that was stopped leaves

    def test_a_stopped_run_leaves_what_failed_and_what_was_running(self):
        for stop, code in (("terminate", 143), ("kill", -9)):
            with self.subTest(stop):
                p = self.launch("endless", "UI", lanes=2)
                until(lambda: (self.work / "failed").exists() and len(self.failures()) == 2)
                getattr(p, stop)()
                if stop == "terminate":
                    self.assertIn("until then: 0 passed, 1 failed", self.ends(p, code, r"not finished \(stopped by a signal\)"))
                p.wait(timeout=5)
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
        self.ends(self.launch("pass", "--failed"), 2, r"not run \(no failures on record here: the last complete run passed; run .*\)")
        self.finish(self.launch("exit", "UI"), 1)
        self.ends(self.launch("pass", "--failed"), 2, r"not run \(no failures on record here; run .*\)")

    def test_a_run_stopped_during_the_speed_check_has_its_verdict(self):
        self.settings(without=[])
        self.tool("xcrun", """echo '{"devices":{"com.apple.CoreSimulator.SimRuntime.iOS-27-2":[{"udid":"first"}]}}'""")
        (self.bin / "speed").mkdir()
        self.tool("speed/check.sh", ": > $HOME/checking; exec /bin/sleep 20")
        p = self.launch("pass", "UI")
        until((self.home / "checking").exists)
        self.assertEqual(len(list((self.work / "runs").glob("*/result.json"))), 1)
        p.terminate()
        _, out = self.finish(p)
        self.assertLess(out.index("2 passed"), out.index("checking the speed library"))
        self.tool("speed/check.sh", "exit 0")
        self.finish(self.launch("pass", "UI"))
        self.assertEqual(json.loads((self.home / "checked.json").read_text()), {"iOS-27-2": True})
        _, out = self.finish(self.launch("pass", "UI"))
        self.assertNotIn("checking", out)
        (self.home / "checked.json").unlink()
        self.tool("speed/check.sh", "exec /bin/sleep 20")
        _, out = self.finish(self.launch("pass", "UI", CHECK=".5"))
        self.assertRegex(out, r"\nit failed with iOS-27-2 and stays off, until you delete \S+/checked\.json: it took longer than 0\.5 s\n")
        _, out = self.finish(self.launch("pass", "UI"))
        self.assertNotIn("checking", out)
        self.assertIn("speed", self.calls()[-1]["data"]["UI"]["EnvironmentVariables"]["IOS_SLIM_WITHOUT"])

    # What it says on the way

    def test_how_far_it_is_after_a_minute_without_a_word(self):
        self.settings(timeout=3)
        _, out = self.finish(self.launch("talks", "UI", QUIET=".2"), 1)
        self.assertRegex(out, r"\nrunning: 2 passed, 0 failed, \d s\n")

    def test_a_build_and_what_comes_before_it_say_that_they_go_on(self):
        self.settings(prepare="/bin/sleep .5")
        out = self.ends(self.launch("slow-build", "--build", QUIET=".2"), 0, r"built \(.*\)")
        self.assertRegex(out, r"\Aprepare: 0 s so far\n(prepare: .*\n)*building: \.ios-slim/build\.log has the output\nbuilding: 0 s so far\n")

    def test_the_picture_of_a_stall_is_named(self):
        self.tool("xcrun", """[ "$2" = io ] && : > "$5"; echo '{"devices":{}}'""")
        _, out = self.finish(self.launch("twice", "UI"), 1)
        path = r"/\S+/failures/stall-UI_Alpha_testTwo\.png"
        self.assertRegex(out, rf"stalled: UI/Alpha/testTwo \(.*\); trying it once more\. Picture: {path}\n")
        self.assertRegex(out, rf"FAILED UI/Alpha/testTwo .*\n  stalled twice.*\n  on the screen then: {path}\n")

    def test_the_details_of_ten_failures_are_enough(self):
        _, out = self.finish(self.launch("many", "UI"), 1)
        self.assertEqual((out.count("\nfailed: "), out.count("\nFAILED ")), (12, 10))
        self.assertRegex(out, r"\n… and 2 more, all in \.ios-slim/runs/\S+/result\.json\n")

    # What Xcode and the libraries are told

    def test_only_an_xcode_that_knows_it_is_told_not_to_diagnose(self):
        for version, args, told in (("15.4", (), False), ("16.0", (), True), ("27.3", ("--without", "all"), False)):
            with self.subTest(version):
                self.tool("xcodebuild", f'[ "$1" = -version ] || exit 2; echo Xcode {version}; echo Build version 1')
                self.finish(self.launch("pass", "UI", *args))
                self.assertEqual("-collect-test-diagnostics" in self.calls()[-1]["args"], told)

    def test_the_parts_that_are_left_out(self):
        self.finish(self.launch("pass", "--without", "taps,slim", "UI"))
        ui = self.calls()[0]["data"]["UI"]
        for env in ("EnvironmentVariables", "UITargetAppEnvironmentVariables"):
            self.assertEqual(ui[env]["IOS_SLIM_WITHOUT"], "changes,covered,first,idle,libraries,lost,speed,start,still,touch")


class Parts(Sandbox):
    def test_slim_is_a_part(self):
        for without, slim in (([], True), (["all"], True), (["slim"], False)):
            with patch.object(runner.slim, "boot") as boot:
                runner.boot("id", {"keep": [], "without": without}, print)
            self.assertEqual(boot.call_args[1]["slim"], slim)

    def test_names_in_every_alphabet_have_files_of_their_own(self):
        self.assertEqual([runner.file_name(f"UI/Größe/test{word}") for word in ("ログイン", "検索", "_a b")],
                         ["UI_Größe_testログイン", "UI_Größe_test検索", "UI_Größe_test_a_b"])
        self.assertIn(r'"[^A-Za-z0-9\\u0080-\\U0010FFFF]+"', (ROOT / "inject/runner/Suites.swift").read_text())

    @mac
    def test_git_ignores_the_project_folder(self):
        self.tool("git", 'exec /usr/bin/git "$@"')
        subprocess.run(["git", "init", "-q"], check=True)
        (self.project / ".gitignore").write_text("ios/\n")
        (self.project / "Shared.swift").touch()
        root = self.project / "ios"
        (root / "App").mkdir(parents=True)
        source = root / "App/A.swift"
        source.touch()
        names = runner.files(root, [])
        self.assertIn("../Shared.swift", names)
        before = runner.fingerprint(root, names)
        source.write_text("struct A {}")
        self.assertNotEqual(before, runner.fingerprint(root, runner.files(root, [])))

    @mac
    def test_the_whole_repository_is_looked_at(self):
        self.tool("git", 'exec /usr/bin/git "$@"')
        subprocess.run(["git", "init", "-q"], check=True)
        for name in ("apps/ios/App.swift", "apps/ios/.ios-slim/built.json", "apps/mac/.ios-slim.json", "apps/mac/.ios-slim/a", "packages/größe/K.swift",
                     "packages/Read.md", "docs/a.txt", "apps/ios/docs/a.txt"):
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        (self.project / ".ios-slim.json").unlink()
        found = lambda *ignore: runner.files(str(self.project / "apps/ios"), ignore)
        self.assertEqual(found("*.md"), ["../../docs/a.txt", "../../packages/größe/K.swift", "App.swift", "docs/a.txt"])
        self.assertEqual(found("*.md", "docs/*", "../../docs/*"), ["../../packages/größe/K.swift", "App.swift"])

    def test_what_makes_a_project(self):
        made = ["project.yml", "Podfile.lock", "Workspace.swift", "Tuist.swift", "Tuist/Package.swift"]
        for folder in ("", "ios/", "../../apps/ios/"):
            self.assertTrue(all(runner.MAKES.fullmatch(folder + name) for name in made))
        self.assertFalse(any(map(runner.MAKES.fullmatch, ("App/MyProject.swift", "MyTuist/a", "Podfile.md"))))

    @mac
    def test_a_use_is_on_record_until_lane_down_runs(self):
        self.tool("git", "exit 1")
        os.environ["PATH"] += ":/bin:/usr/bin"
        used = lambda: [p.read_text().split(" ", 1)[1] for p in self.home.glob("lane-2-*.used")]
        lane = {"down": 'echo "$IOS_SLIM_LANE" >> down', "idle": 1}
        runner.idle(str(self.project), "2", "id", lane)
        runner.idle(str(self.project), "2", "id", lane)   # used again: the first one has nothing to do
        self.assertEqual(used(), [str(self.project)])
        until((self.project / "down").exists)
        self.assertEqual(used(), [])
        time.sleep(.2)
        self.assertEqual((self.project / "down").read_text(), "2\n")

    @mac
    def test_a_library_build_that_fails_without_an_error_line(self):
        self.tool("build.sh", "echo 'mkdir: /x: Operation not permitted'; exit 1")
        said = []
        with patch.object(runner, "INJECT", str(self.bin)), patch.object(runner, "xcode_version", lambda: "Xcode 16"):
            self.assertIsNone(runner.libraries(said.append))
        self.assertIn("Operation not permitted", said[0])


class TestSharing(unittest.TestCase):
    def run_of(self, ui, times, tests=True):
        run = object.__new__(runner.Run)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        run.queue, run.ui, run.times, run.shares_tests, run.alone = folder.name, ui, times, tests, False
        run.a, run.c, run.order = SimpleNamespace(lanes=None), {"lanes": None}, sorted(times)
        run.logs = [SimpleNamespace(classes={"UI/A": 5, "UI/B": 2})]
        for name in ("taken", "tests"):
            os.mkdir(f"{run.queue}/{name}")
        return run

    def put(self, run, *names, text="1"):
        for name in names:
            Path(run.queue, name).write_text(text)

    def test_what_one_more_lane_could_do(self):
        run = self.run_of(["UI"], {})
        self.assertEqual(run.left(), 2)
        self.put(run, "tests/UI.A", text="t1\nt2\nt3\nt4\nt5")
        self.put(run, "tests/UI.B", text="t1\nt2")
        self.put(run, "taken/UI.A", "taken/UI.B", "taken/UI.A t1")
        self.assertEqual(run.left(), 1)   # four of A's; B's two are over too soon
        self.put(run, "taken/UI.A t5")
        self.assertEqual(run.left(), 0)
        os.remove(run.queue + "/taken/UI.A")   # whoever had it gave its simulator back
        self.assertEqual(run.left(), 1)
        self.put(run, "taken/UI.A t2", "taken/UI.A t3", "taken/UI.A t4")
        self.assertEqual(run.left(), 0)

    def test_a_taken_class_is_nobody_elses_if_classes_stay_whole(self):
        run = self.run_of(["UI"], {}, tests=False)
        self.put(run, "taken/UI.A")
        self.assertEqual(run.left(), 1)

    def test_one_class_is_worth_several_lanes_only_if_tests_are_shared(self):
        for tests, lanes in ((True, 4), (False, 1)):
            run = self.run_of(["UI/A"], {"UI/A": 90.0}, tests)
            run.logs = []
            self.assertEqual(run.want(), lanes)
        self.assertEqual(self.run_of(["UI/A/testOne"], {"UI/A": 900.0}).want(), 1)

    def test_classes_that_never_ran_count_too(self):
        run = self.run_of(["UI"], {"UI/A": 10.0}, tests=False)
        run.logs = [SimpleNamespace(classes={f"UI/{name}": 1 for name in "ABCDEFGHI"})]
        self.assertEqual(run.want(), 2)   # 90 s

    def test_a_project_has_a_limit_of_its_own(self):
        for times in ({}, {f"UI/{name}": 100.0 for name in "ABCDEFGHI"}):
            for tests in (True, False):
                run = self.run_of(["UI"], times, tests)
                run.c["lanes"] = 2
                self.assertEqual(run.want(), 2)
                run.a.lanes = 3   # said for this run
                self.assertEqual(run.want(), 3)
