import json, os, re, select, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ios_slim import config, queue, runner
from support import Command, ROOT, until


class TestRunner(Command):
    def test_repeat_must_ask_for_at_least_one_round(self):
        for number in ("0", "-1"):
            self.ends(self.launch("pass", "UI", "--repeat", number), 2, r"not run \(--repeat.*at least 1.*\)")
        self.assertFalse((self.home / "builds").exists())

    def test_two_runs_in_one_folder_take_turns(self):
        first = self.launch("hold", "UI")
        until((self.home / "inside").exists)
        second = self.launch("pass", "UI")
        self.assertTrue(select.select([second.stdout], [], [], 4)[0])
        self.assertRegex(second.stdout.readline(), rf"another run in this folder is going \(pid {first.pid}, for \d+ s\); "
                                                   r".*your own earlier run, stop this one")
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
        times = self.home / "times" / (config.project_key(str(self.project)) + ".json")
        times.parent.mkdir()
        times.write_text('{"UI/Alpha": 1}')   # somebody ran one class
        result, _ = self.finish(self.launch("late", lanes=0))
        self.assertEqual((result["lanes"], len(result["tests"])), (2, 8))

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

    def test_waiting_for_a_simulator_is_not_the_runs_time(self):
        self.devices("only")
        other = queue.join(os.getpid(), 1, "somebody else's")
        self.assertEqual(queue.wait(other, stop=lambda: True), ("1", "only"))
        queue.ready(other, "1")
        self.settings(timeout=1)
        p = self.launch("pass", "UI")
        until(lambda: len(json.loads(Path(queue.STATE).read_text())["jobs"]) == 2)
        time.sleep(1.5)
        queue.done(other)
        result, _ = self.finish(p)
        self.assertGreater(result["waited"], 1.4)
        self.assertLess(result["seconds"], 1)

    def test_what_a_second_lane_saw_fail_stays_failed(self):
        (self.home / "release").touch()
        for how in ("unshared-fail", "unshared-error"):
            with self.subTest(how):
                result, _ = self.finish(self.launch(how, "Unit", "UI", lanes=2), 1)
                self.assertEqual(result["tests"]["UI/Alpha/testOne"]["state"], "failed")
                (self.home / "second-began").unlink()

    def test_what_a_second_lane_was_cut_off_in_counts_where_it_ran(self):
        result, _ = self.finish(self.launch("unshared-cut", "Unit", "UI", "--repeat", "2", lanes=2))
        ui = {(t["state"], t["failures"], t["rounds"]) for n, t in result["tests"].items() if n != "unit()"}
        self.assertEqual(ui, {("passed", 0, 2)})

    def test_the_plan_is_named_if_one_was_picked(self):
        _, out = self.finish(self.launch("pass", "UI", "--plan", "Fast"))
        self.assertRegex(out, r"\nrun: \S+ \(scheme Sample, plan Fast\)\n")

    def test_the_help_ends_with_where_the_settings_are(self):
        out, _ = self.launch("pass", "--help").communicate(timeout=60)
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
        self.ends(self.launch("pass", "--without", "touch"), 2,
                  r"not run \(no part called touch .*waits, taps, scroll, session, speed, slim and all.*\)")
        self.ends(self.launch("pass", "Nope"), 2, r"not run \(no test target Nope .*\)")
        self.settings(skip=["UI", "Unit"])
        self.ends(self.launch("pass"), 2, r"not run \(nothing to run: .*\)")
        self.settings(schem="Sample")
        self.ends(self.launch("pass"), 2, r"not run \(.*\bschem\b.*\)")
        self.assertFalse((self.home / "calls").exists())

    def test_a_sandbox(self):
        self.addCleanup(self.project.chmod, 0o700)
        self.project.chmod(0o500)
        out = self.ends(self.launch("pass"), 2, r"not run \(can't write .*sandbox.*\)")
        self.assertIn("Don't set IOS_SLIM_HOME", out)

    def test_a_mistake_of_ours_shows_its_traceback(self):
        out = self.ends(self.launch("bug", "UI"), 2,
                        r"not run \(a bug in ios-slim: tell the user, and use `--without all` meanwhile\. KeyError: .*\)")
        self.assertIn("Traceback", out)

    def test_three_simulators_that_do_not_boot(self):
        out = self.ends(self.launch("no-boot", "UI"), 2, self.THREE)
        self.assertEqual(out.count("did not come up: it did not boot"), 3)

    def test_a_lane_that_cannot_be_used_after_the_boot_counts_as_one(self):
        (self.home / "scratch").write_text("somebody's file")
        out = self.ends(self.launch("pass", "UI"), 2, self.THREE)
        self.assertEqual(len(re.findall("did not come up: .*/scratch is a link, a file", out)), 3)

    def test_a_signal_while_a_simulator_boots(self):
        p = self.launch("slow-boot", "UI")
        until((self.home / "inside").exists)
        p.terminate()
        self.ends(p, 143, r"not finished \(stopped by a signal\)")

        lane = json.loads(Path(queue.STATE).read_text())["lanes"]["1"]
        self.assertTrue(lane["job"], "lent again while its boot may still go on")

    def test_a_class_that_nobody_can_take_is_run_once(self):
        self.devices("only")
        self.finish(self.launch("long-name", "UI", lanes=2))
        self.assertEqual(len(self.calls()), 1)

    def test_the_simulator_kept_for_the_speed_check_is_not_waited_for(self):
        self.devices("only")
        self.settings(without=[])
        self.tool("xcrun", """echo '{"devices":{"com.apple.CoreSimulator.SimRuntime.iOS-27-2":[{"udid":"only"}]}}'""")
        (self.bin / "speed").mkdir()
        self.tool("speed/check.sh", "exit 0")
        _, out = self.finish(self.launch("left", "UI", lanes=2), 1)
        self.assertIn("0 of the 1 tests of UI/Beta", out)

    def test_no_lane_gives_way_between_two_configurations(self):
        with patch.object(runner.queue, "join", side_effect=KeyError) as join:
            for count, asked in ((1, True), (2, False)):
                run = TestSharing.run_of(self, ["UI"], {})
                run.plan.args.tests, run.plan.configurations, run.results.root = [], {"UI": count}, str(self.project)
                self.assertRaises(KeyError, run.execute)
                self.assertEqual(bool(join.call_args[1]["yield_dir"]), asked)

    def test_a_run_that_the_guard_stopped_says_where_the_reason_is(self):
        (self.bin / "machine.py").write_text("import os, sys, time\n"
                                             "while not os.path.exists(os.environ['HOME'] + '/inside'): time.sleep(.01)\n"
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
                self.ends(self.launch("pass", "UI"), 2,
                          rf"not run \({link.relative_to(self.project)} is a symbolic link.*Remove the link.*\)")
                self.assertEqual(len(list((self.base / "elsewhere" / "runs").iterdir())), 14)
                link.unlink()
        (self.base / "elsewhere" / "runs").rename(self.work / "runs")
        self.finish(self.launch("pass", "UI"))
        left = sorted(p.name for p in (self.work / "runs").iterdir())
        self.assertEqual(left[:-1], sorted(ours[-9:] + theirs))


class TestSharing(unittest.TestCase):
    def run_of(self, ui, times, tests=True):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        plan = SimpleNamespace(class_dir=folder.name, ui=ui, shares_tests=tests, single_lane=False,
                               args=SimpleNamespace(lanes=None), settings={"lanes": None})
        results = SimpleNamespace(times=times, logs=[SimpleNamespace(classes={"UI/A": 5, "UI/B": 2}, state={})])
        for name in ("taken", "tests"):
            os.mkdir(f"{plan.class_dir}/{name}")
        return runner.Run(plan, results)

    def put(self, run, *names, text="1"):
        for name in names:
            Path(run.plan.class_dir, name).write_text(text)

    def test_what_one_more_lane_could_do(self):
        run = self.run_of(["UI"], {})
        self.assertEqual(run.classes_left(), 2)
        self.put(run, "tests/UI.A", text="t1\nt2\nt3\nt4\nt5")
        self.put(run, "tests/UI.B", text="t1\nt2")
        self.put(run, "taken/UI.A", "taken/UI.B", "taken/UI.A t1")
        self.assertEqual(run.classes_left(), 1)   # four of A's; B's two are over too soon
        self.put(run, "taken/UI.A t5")
        self.assertEqual(run.classes_left(), 0)
        os.remove(run.plan.class_dir + "/taken/UI.A")   # whoever had it gave its simulator back
        self.assertEqual(run.classes_left(), 1)
        self.put(run, "taken/UI.A t2", "taken/UI.A t3", "taken/UI.A t4")
        self.assertEqual(run.classes_left(), 0)

    def test_what_ran_though_nobody_could_take_it_is_done(self):
        run = self.run_of(["UI"], {})
        run.results.logs[0].state = {"UI/A/t1": "passed"}
        self.assertEqual(run.classes_left(), 1)
        self.put(run, "tests/UI.A", text="t1\nt2\nt3\nt4")
        self.put(run, "taken/UI.A", "taken/UI.B")
        self.assertEqual(run.classes_left(), 0)

    def test_a_taken_class_is_nobody_elses_if_classes_stay_whole(self):
        run = self.run_of(["UI"], {}, tests=False)
        self.put(run, "taken/UI.A")
        self.assertEqual(run.classes_left(), 1)

    def test_one_class_is_worth_several_lanes_only_if_tests_are_shared(self):
        for tests, lanes in ((True, 4), (False, 1)):
            run = self.run_of(["UI/A"], {"UI/A": 90.0}, tests)
            run.results.logs = []
            self.assertEqual(run.lanes_needed(), lanes)
        self.assertEqual(self.run_of(["UI/A/testOne"], {"UI/A": 900.0}).lanes_needed(), 1)

    def test_classes_that_never_ran_count_too(self):
        run = self.run_of(["UI"], {"UI/A": 10.0}, tests=False)
        run.results.logs = [SimpleNamespace(classes={f"UI/{name}": 1 for name in "ABCDEFGHI"})]
        self.assertEqual(run.lanes_needed(), 2)   # 90 s

    def test_a_project_has_a_limit_of_its_own(self):
        for times in ({}, {f"UI/{name}": 100.0 for name in "ABCDEFGHI"}):
            for tests in (True, False):
                run = self.run_of(["UI"], times, tests)
                run.plan.settings["lanes"] = 2
                self.assertEqual(run.lanes_needed(), 2)
                run.plan.args.lanes = 3   # said for this run
                self.assertEqual(run.lanes_needed(), 3)
