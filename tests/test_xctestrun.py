import json, plistlib

from ios_slim import queue, xctestrun
from support import Command, until


class TestPlan(Command):
    def test_stock_run_uses_unmodified_settings_and_one_lane(self):
        p = self.launch("stock", "UI", "--without", "all", lanes=2)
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

    def test_a_stock_run_adds_nothing_to_a_bare_target(self):
        keys = ("EnvironmentVariables", "UITargetAppEnvironmentVariables", "TestingEnvironmentVariables")
        for given, target in (({}, {}), ({"PORT": "1"}, {k: {"PORT": "1"} for k in keys})):
            run = {"UI": {"IsUITestBundle": True}}
            xctestrun.prepare(run, None, {"without": ["all"]}, {}, given)
            self.assertEqual(run, {"UI": {"IsUITestBundle": True, **target}})

    def test_what_the_project_skips_runs_when_it_is_named(self):
        settings = self.project / ".ios-slim.json"
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), skip=["UI/Alpha/testTwo"])))
        result, _ = self.finish(self.launch("pass", "UI"))
        self.assertEqual(list(result["tests"]), ["UI/Alpha/testOne"])
        result, _ = self.finish(self.launch("pass", "UI/Alpha/testTwo"))
        self.assertEqual(list(result["tests"]), ["UI/Alpha/testTwo"])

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

    def test_swift_testing_ui_tests_stay_on_one_lane(self):
        p = self.launch("swiftui", "UI", lanes=2)
        until((self.home / "inside").exists)
        with queue.locked() as (state, _):
            self.assertEqual([job["want"] for job in state["jobs"].values()], [1])
        (self.home / "release").touch()
        _, out = self.finish(p)
        self.assertIn("one simulator for all of it: UI has", out)

    def test_part_of_a_swift_ui_target_stays_on_one_lane_too(self):
        p = self.launch("swiftui", "UI/Alpha", lanes=2)
        until((self.home / "inside").exists)
        with queue.locked() as (state, _):
            self.assertEqual([job["want"] for job in state["jobs"].values()], [1])
        (self.home / "release").touch()
        self.finish(p)

    def test_a_target_that_the_project_skips(self):
        settings = self.project / ".ios-slim.json"
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), skip=["Unit"])))
        self.finish(self.launch("pass"))
        self.finish(self.launch("pass", "UI", "Unit/Some/test"), 1)
        self.assertEqual([c["only"] for c in self.calls()], [["UI"], ["Unit/Some/test", "UI"]])

    def test_backwards_reaches_the_runner_or_the_run_fails(self):
        self.finish(self.launch("pass", "--backwards", "--share", "tests", "UI"))
        env = self.calls()[0]["data"]["UI"]["EnvironmentVariables"]
        self.assertEqual((env["IOS_SLIM_BACKWARDS"], env["IOS_SLIM_SHARE"]), ("1", "tests"))
        for scenario, target in (("unordered", "UI"), ("silent", "UI"), ("mixed", "Unit")):
            _, out = self.finish(self.launch(scenario, "--backwards", target), 1)
            self.assertIn("nothing ran backwards", out)

    def test_repeat_shares_whole_classes(self):
        self.finish(self.launch("pass", "--repeat", "2", "--share", "tests", "UI"))
        self.assertEqual(self.calls()[0]["data"]["UI"]["EnvironmentVariables"]["IOS_SLIM_SHARE"], "classes")

    def test_the_parts_that_are_left_out(self):
        self.finish(self.launch("pass", "--without", "taps,slim", "UI"))
        ui = self.calls()[0]["data"]["UI"]
        for env in ("EnvironmentVariables", "UITargetAppEnvironmentVariables"):
            self.assertEqual(ui[env]["IOS_SLIM_WITHOUT"], "changes,covered,first,idle,libraries,lost,speed,start,still,touch")
