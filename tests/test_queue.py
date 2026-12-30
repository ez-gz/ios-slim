import contextlib, json, os, select, signal, subprocess, sys, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ios_slim import config, core, queue
from support import ROOT, Sandbox, mac, until


CLI = "-c", "from ios_slim import cli; cli.main()"
FAKE_RUN = "-c", "from ios_slim import cli, slim; slim.boot = lambda *a, **kw: None; cli.main()", "run", "--"


class State(Sandbox):
    def test_empty_home_is_not_the_project(self):
        p = self.start("-c", "from ios_slim import config, machine; print(config.HOME, machine.HANGS)",
                       PYTHONPATH=str(ROOT), IOS_SLIM_HOME="")
        home = self.home / ".cache/ios-slim"
        self.assertEqual(p.communicate(timeout=60)[0], f"{home} {home}/hangs.jsonl\n")

    def test_turn_removed_while_waiting(self):
        path = self.home / "turn-build"
        with patch("fcntl.flock", side_effect=lambda *_: path.unlink()), self.assertRaisesRegex(queue.Refused, "uninstalled"):
            with queue.take_turn("build"):
                self.fail("got a turn on a deleted file")

    def test_old_state(self):
        with queue.locked() as (state, _):
            state["unknown"] = True
        with queue.locked() as (state, _):
            self.assertTrue(state["unknown"])

    def test_preserve_broken_state(self):
        Path(queue.STATE).write_text("{broken")
        with queue.locked() as (state, _):
            self.assertFalse(state["jobs"])
        self.assertEqual(Path(queue.STATE + ".broken").read_text(), "{broken")

    def test_explain(self):
        self.assertIsNone(config.explain(KeyError("bug")))
        self.assertIsNone(config.explain(SystemExit(2)))
        self.assertEqual(config.explain(SystemExit("ios-slim: no")), "no")
        self.assertEqual(config.explain(queue.Refused("busy")), "busy")
        for error in (PermissionError(13, "denied", "/place"), OSError("Operation not permitted")):
            text = config.explain(error)
            self.assertIn(error.filename or str(self.home), text)
            self.assertIn("Don't set IOS_SLIM_HOME", text)
        text = config.explain(subprocess.CalledProcessError(1, ["xcrun", "simctl"], stderr=b"old" + b"x" * 300))
        self.assertIn("`xcrun simctl` failed: " + "x" * 300, text)
        self.assertNotIn("old", text)
        self.assertIn("CoreSimulatorService", text)

    def test_project_questions(self):
        settings = self.project / config.FILE
        settings.write_text('{"scheem":"App"}')
        with self.assertRaises(SystemExit) as raised:
            config.project()
        self.assertIn('has no setting "scheem". The settings are: project, workspace', str(raised.exception))
        self.assertIn(str(ROOT / "ios_slim/config.py"), str(raised.exception))
        root = str(self.project)
        settings.unlink()
        with self.assertRaisesRegex(SystemExit, f'one level below.*Write {settings}: .*"prepare": "tuist generate --no-open"'):
            config.find_xcode(root, dict(config.PROJECT))
        (self.project / "Package.swift").touch()
        with self.assertRaisesRegex(SystemExit, r"needs an Xcode project.*ios-slim run -- sh -c .*id=\$SIM_UDID"):
            config.find_xcode(root, dict(config.PROJECT))
        for suffix, key in (("xcodeproj", "project"), ("xcworkspace", "workspace")):
            for name in ("one", "two"):
                (self.project / name / ("App." + suffix)).mkdir(parents=True)
            with self.assertRaises(SystemExit) as raised:
                config.find_xcode(root, dict(config.PROJECT))
            self.assertIn(f'one/App.{suffix}, two/App.{suffix}. Write {settings}: {{"{key}": "ONE OF THESE"}}',
                          str(raised.exception))
        settings.write_text('{"workspace":"one/App.xcworkspace"}')
        self.tool("xcodebuild", """echo '{"workspace":{"schemes":["A","B"]}}'""")
        with self.assertRaises(SystemExit) as raised:
            config.find_xcode(root, dict(config.PROJECT, workspace="one/App.xcworkspace"))
        self.assertIn(f'which scheme? A, B. Add to {settings}: {{"scheme": "ONE OF THESE"}}', str(raised.exception))

    def test_deep_projects_are_hints_not_guesses(self):
        (self.project / config.FILE).unlink()
        for name in ("apps/one/App.xcodeproj/project.xcworkspace", "apps/two/ios/App.xcworkspace",
                     "apps/three/ios/demo/App.xcodeproj", "Pods/Pods.xcodeproj", "apps/Pods/Other.xcodeproj",
                     "Pods.xcodeproj/project.xcworkspace"):
            (self.project / name).mkdir(parents=True)
        for folders in ("apps/one, apps/two/ios", "apps/three/ios/demo"):
            with self.assertRaises(SystemExit) as raised:
                config.find_xcode(str(self.project), dict(config.PROJECT))
            self.assertTrue(str(raised.exception).endswith("Run `ios-slim test` in: " + folders), raised.exception)
            self.tool("git", r"""printf 'apps/three/ios/demo/App.xcodeproj/project.pbxproj\0apps/Pods/Other.xcodeproj/project.pbxproj\0'""")

    def test_mixed_project_and_workspace_need_different_keys(self):
        (self.project / "a/App.xcodeproj").mkdir(parents=True)
        (self.project / "b/App.xcworkspace").mkdir(parents=True)
        with self.assertRaisesRegex(SystemExit, '"project": "ONE OF THESE".*or .*"workspace": "ONE OF THESE"'):
            config.find_xcode(str(self.project), dict(config.PROJECT))

    def test_no_scheme_to_choose(self):
        self.tool("xcodebuild", """echo '{"project":{"schemes":[]}}'""")
        with self.assertRaisesRegex(SystemExit, "Share a scheme in Xcode"):
            config.find_xcode(str(self.project), dict(config.PROJECT, project="App.xcodeproj"))

    def test_scheme_named_like_the_project_still_comes_first(self):
        (self.project / "Pods/Target Support Files/Support").mkdir(parents=True)
        self.tool("xcodebuild", """echo '{"workspace":{"schemes":["Support","Pods-App","App","Lib-Package","Lib (Package)"]}}'""")
        for name, expected in (("Support", "Support"), ("Other", "App")):
            c = dict(config.PROJECT, workspace=name + ".xcworkspace")
            config.find_xcode(str(self.project), c)
            self.assertEqual(c["scheme"], expected)

    def test_run_and_turn_need_an_executable(self):
        (self.project / "script").touch()
        for name in ("missing", "./script"):
            for command in (FAKE_RUN, (*CLI, "turn", "x", "--")):
                p = self.start(*command, name, PYTHONPATH=str(ROOT))
                self.assertEqual(p.communicate(timeout=60)[0], f"ios-slim: can't run {name}: not found or not executable\n")
                self.assertNotEqual(p.returncode, 0)

    def test_run_help_quotes_the_id_for_the_inner_shell(self):
        p = self.start(*CLI, "run", "--help", PYTHONPATH=str(ROOT))
        self.assertIn("""run -- sh -c 'CMD "$SIM_UDID"'""", p.communicate(timeout=60)[0])

    def test_command_errors_and_watch_without_a_terminal(self):
        for args, message in [(("test", "--json"), "--json shows the queue"), (("--json", "test"), "result.json"),
                              (("doctr",), "ios-slim doctor"),
                              (("status",), "`ios-slim` alone shows the queue, `ios-slim --help` the commands"),
                              (("turn", "build", "xcodebuild"), "turn build -- xcodebuild")]:
            p = self.start(*CLI, *args, PYTHONPATH=str(ROOT))
            text, _ = p.communicate(timeout=60)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn(message, text)
            self.assertNotIn("usage:", text)
            if args[0] == "test":
                self.assertEqual(p.returncode, 2)
                self.assertTrue(text.splitlines()[-1].startswith("RESULT: not run"))
        p = self.start(*CLI, "watch", PYTHONPATH=str(ROOT))
        self.assertEqual(p.communicate(timeout=60)[0], "0 busy, 0 on, 2 at most\n")

    def test_turn_names_the_holder_without_erasing_it(self):
        with queue.take_turn("build") as lock:
            note = Path(lock.name).read_text()
            p = self.start(*CLI, "turn", "build", "--", "/bin/echo", "done", PYTHONPATH=str(ROOT))
            self.assertTrue(select.select([p.stdout], [], [], 5)[0])
            self.assertIn(f"waiting for the build turn: project (pid {os.getpid()}) has had it for", p.stdout.readline())
            self.assertEqual(Path(lock.name).read_text(), note)
        self.assertEqual(p.communicate(timeout=60)[0], "done\n")


class Device(Sandbox):
    def test_one_that_the_user_has_named_since_is_not_deleted(self):
        self.devices("old")
        with patch.object(queue, "delete") as delete:
            queue.discard(dict(udid="old", state="Shutdown"), "1")
            delete.assert_not_called()

    def test_only_ios_slim_names(self):
        path = self.home / "config.json"
        path.write_text('{"name":"iPhone"}')
        with self.assertRaisesRegex(SystemExit, 'name.*ios-slim'):
            config.mac()
        path.write_text('{"name":"ios-slim-dev"}')
        self.assertEqual(config.mac()["name"], "ios-slim-dev")

    def test_newest_iphone_on_the_newest_ios_that_has_it(self):
        def ios(version, *names, ok=True):
            identifier = "com.apple.CoreSimulator.SimRuntime.iOS-" + version.replace(".", "-")
            return dict(isAvailable=ok, version=version, identifier=identifier, supportedDeviceTypes=[dict(name=n) for n in names])
        listed = dict(runtimes=[ios("26.10", "iPhone 9", "iPhone 16", "iPhone 17"), ios("26.2", "iPhone 17"), ios("18.0", "iPhone 8"),
                                ios("27.0", "iPhone 17 Pro", "iPhone 18e", "iPhone 16"), ios("28.0", "iPhone 20", ok=False)])
        def said(device):
            name, runtime = queue.kind_of_simulator(listed, device)
            return name, runtime["version"] if runtime else None
        self.assertEqual(said(None), ("iPhone 17", "26.10"))
        self.assertEqual(said("iPhone 16"), ("iPhone 16", "27.0"))
        self.assertEqual(said("iPhone 8"), ("iPhone 8", "18.0"))
        self.assertEqual(said("iPad"), ("iPad", None))
        self.assertEqual(queue.kind_of_simulator({}, None), ("iPhone", None))

    def test_made_once_and_found_after_that(self):
        (self.home / "config.json").write_text(json.dumps(dict(device="iPhone 17")))
        ios = "com.apple.CoreSimulator.SimRuntime.iOS-27-2"
        listed = dict(devicetypes=[dict(name="iPhone 17", identifier="kind")], devices={ios: [dict(name="iPhone 17", udid="the user's")]},
                      runtimes=[dict(isAvailable=True, version="27.2", identifier=ios, supportedDeviceTypes=[dict(name="iPhone 17")])])

        def run(command, **_):
            if command[2] == "create":
                self.assertEqual(command[3:], ["ios-slim 1", "kind", ios])
                listed["devices"][ios].append(dict(name="ios-slim 1", udid="new"))
                return SimpleNamespace(stdout="new\n")
            return SimpleNamespace(stdout=json.dumps(listed))
        with patch("subprocess.run", side_effect=run) as asked:
            self.assertEqual([queue.simulator("1"), queue.simulator("1")], ["new", "new"])
            self.assertEqual(asked.call_count, 3)

    def test_another_device_or_ios_makes_a_new_one_and_the_old_one_goes_if_nobody_can_have_it(self):
        (self.home / "config.json").write_text(json.dumps(dict(device="iPad")))
        ios, older = ("com.apple.CoreSimulator.SimRuntime.iOS-" + v for v in ("27-2", "26-0"))
        old = dict(name="ios-slim 1", udid="old", deviceTypeIdentifier="phone", state="Shutdown", isAvailable=True)
        me, them = "12"
        lane = lambda job, udid: dict(job=job, udid=udid, since=0, opening=False, yielding=False)
        for what, where, change, lanes, deleted in [
                ("another device", ios, {}, {}, True),
                ("another iOS", older, dict(deviceTypeIdentifier="pad"), {}, True),
                ("on, maybe another queue's", ios, dict(state="Booted"), {"1": lane(me, "other")}, False),
                ("on, and this lane's last", ios, dict(state="Booted"), {"1": lane(me, "old")}, True),
                ("another lane has it", ios, {}, {"1": lane(me, None), "2": lane(them, "old")}, False),
                ("its iOS isn't mounted yet", older, dict(isAvailable=False), {}, False)]:
            with self.subTest(what):
                Path(queue.STATE).write_text(json.dumps(dict(core.new_state(), lanes=lanes, jobs={
                    j: dict(id=j, session=j, want=1, joined=0, pid=os.getpid(), pid_started="unknown") for j in (me, them)})))
                folder = self.base / "SimDevice.old"
                folder.mkdir(exist_ok=True)
                asked = []

                def simctl(*words):
                    asked.append(words)
                    return SimpleNamespace(stdout="new\n" if words[0] == "create" else json.dumps(dict(
                        devicetypes=[dict(name="iPad", identifier="pad")], devices={where: [{**old, **change}]},
                        runtimes=[dict(isAvailable=True, version="27.2", identifier=ios, supportedDeviceTypes=[dict(name="iPad")])])))
                with patch.object(queue, "simctl", simctl), patch.object(queue, "SERVICES", str(self.base / "SimDevice.")):
                    self.assertEqual(queue.simulator("1"), "new")
                self.assertEqual(asked[1:], [("create", "ios-slim 1", "pad", ios)] + [("delete", "old")] * deleted)
                self.assertEqual(folder.exists(), not deleted)


@mac
class Queue(Sandbox):
    def join(self, want=1):
        return queue.join(os.getpid(), want, "tests", yield_dir=str(self.project))

    def take(self, job):
        return queue.wait(job, stop=lambda: True)

    def test_wait_speaks_after_three_seconds_on_change_and_each_minute(self):
        self.devices("only")
        with patch("time.time", return_value=time.time()) as clock:
            holder = self.join()
            queue.ready(holder, "1")
            os.environ["IOS_SLIM_SESSION"] = "other"
            first, second = self.join(), self.join()
            view = queue.view().splitlines()
            self.assertEqual(view[0], "1 busy, 1 on, 1 at most")
            self.assertNotIn("(you)", view[1])
            self.assertIn("(you)", view[3])
            start, notes = clock.return_value, []

            def tick(_):
                clock.return_value += 1
                if clock.return_value == start + 4:
                    queue.done(first)

            with patch("time.sleep", tick):
                queue.wait(second, stop=lambda: clock.return_value > start + 64,
                           say=lambda text: notes.append((clock.return_value - start, text)))
            self.assertEqual([t for t, _ in notes], [3, 4, 64])
            self.assertIn("2nd in line, 1 of 1 busy. It starts by itself", notes[0][1])
            self.assertIn("1st in line, 4 s so far", notes[1][1])
            notes.clear()
            queue.done(holder, say=notes.append)
            self.assertIn("100% of the simulator time", notes[0])

    def wait_beside(self, code, said, error="", busy=False, seconds=200):
        """(what wait gave, after how many seconds, what it said) on a Mac where machine.py answers this."""
        (self.home / "config.json").write_text(json.dumps(dict(off=0, lanes=2)))
        state = core.new_state()
        if busy:
            state["room"] = dict(ok=True, at=time.time())
        Path(queue.STATE).write_text(json.dumps(state))
        notes, answer = [], SimpleNamespace(returncode=code, stdout=said, stderr=error)
        with patch("time.time", return_value=time.time()) as clock, patch("subprocess.run", return_value=answer), \
                patch.object(queue, "simulator", lambda n: "made " + n):
            if busy:
                queue.ready(self.join(), "1")
                with queue.locked() as (state, _):
                    state["room"] = None
            job, start = self.join(), clock.return_value

            def tick(_):
                clock.return_value += 1
            with patch("time.sleep", tick):
                got = queue.wait(job, stop=lambda: clock.return_value > start + seconds, say=notes.append)
        return got, clock.return_value - start, notes

    def test_the_first_simulator_says_why_it_waits_and_opens_after_two_minutes_if_the_mac_is_only_busy(self):
        got, after, notes = self.wait_beside(1, "CPU only 3% idle (need 8%)\n")
        self.assertEqual(notes[0], "waiting for a simulator: 1st in line, 0 of 2 busy; no more for now: CPU only 3% idle (need 8%). "
                                   "It starts by itself; starting again gains nothing.")
        self.assertRegex(notes[1], r"^waiting for a simulator: 1st in line, 63 s so far; no more for now: CPU only")
        self.assertEqual(got, ("1", "made 1"))
        self.assertTrue(queue.PATIENCE < after < queue.PATIENCE + 10, after)

    def test_a_crash_of_the_meter_is_shown_and_does_not_stop_the_first_one(self):
        got, _, notes = self.wait_beside(1, "", "Traceback\nKeyError: 'x'\n")
        self.assertIn("no more for now: machine.py, which reads the Mac, crashed: KeyError: 'x'.", notes[0])
        self.assertEqual(got, ("1", "made 1"))

    def test_none_opens_in_trouble_or_beside_another(self):
        self.assertIsNone(self.wait_beside(3, "macOS reports critical memory pressure\n")[0])
        self.assertIsNone(self.wait_beside(1, "CPU only 3% idle (need 8%)\n", busy=True)[0])

    def test_a_reading_opens_as_many_as_it_says_less_those_that_are_starting(self):
        self.devices("first", "second", "third", "fourth")
        said = lambda count: patch("subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=f"{count}\n", stderr=""))
        with queue.locked() as (state, _):
            state["room"] = None
        job = self.join(4)
        def held():
            with queue.locked() as (state, _):
                return core.lanes_of(state, job)
        with patch("time.time", return_value=time.time()) as clock:
            with said(3):
                queue.look_for_room()
            self.assertEqual(held(), ["1", "2"])
            clock.return_value += queue.ROOM_FOR + 10   # a new reading would only see two boots
            queue.ready(job, "1")
            self.assertEqual(held(), ["1", "2", "3"])
            queue.ready(job, "2")
            with said(1):
                queue.look_for_room()
            self.assertEqual(held(), ["1", "2", "3"])   # that room is for the third, which is still starting
            queue.ready(job, "3")
            with said(1):
                queue.look_for_room()
            self.assertEqual(held(), ["1", "2", "3", "4"])

    def test_no_wait_message_for_extra_lanes(self):
        self.devices("only")
        job = self.join(2)
        queue.ready(job, self.take(job)[0])
        with patch("time.time", return_value=time.time() + 20), patch("time.sleep"):
            stop = iter((False, True))
            queue.wait(job, stop=lambda: next(stop), say=self.fail)

    def test_enough_returns_a_lane_granted_but_not_yet_taken(self):
        job = self.join(2)
        self.assertEqual(self.take(job), ("1", "first"))
        queue.ready(job, "1")
        with queue.locked() as (state, _):
            self.assertEqual(core.lanes_of(state, job), ["1", "2"])
        queue.enough(job)
        self.assertIsNone(self.take(job))
        self.assertEqual(self.take(self.join()), ("2", "second"))

    def test_one_yield_request_per_waiter(self):
        suite = self.join(2)
        for _ in range(2):
            queue.ready(suite, self.take(suite)[0])
        other = self.join()
        request, = self.project.glob("yield-*")
        request.unlink()
        with queue.locked() as (state, _):
            self.assertFalse(core.lanes_of(state, other))
        self.assertFalse(list(self.project.glob("yield-*")))
        queue.give(suite, "1")
        self.assertEqual(self.take(other), ("1", "first"))

    def test_others_that_stop_waiting_dont_put_off_the_first_lane(self):
        with patch("time.time", return_value=time.time()) as clock:
            with queue.locked() as (state, now):
                state["room"] = dict(ok=False, healthy=True, at=now)
            first = self.join()
            for _ in range(4):
                clock.return_value += 40
                queue.done(self.join())
                with queue.locked() as (state, now):
                    state["room"]["at"] = now
            self.assertEqual(self.take(first), ("1", "first"))

    def test_pid_reuse_and_grace_only_for_lane_holders(self):
        self.devices("first")
        self.assertRegex(queue.started_at(os.getpid()), r"^\d+\.\d{6}$")
        owner, waiter = self.join(), self.join()
        queue.ready(owner, "1")
        with patch.object(queue, "started_at", return_value="unknown"):
            with queue.locked() as (state, _):
                self.assertIn(waiter, state["jobs"])
        with patch.object(queue, "started_at", return_value="1.000001"), patch("time.time", return_value=time.time()) as clock:
            with queue.locked() as (state, _):
                self.assertNotIn(waiter, state["jobs"])
                self.assertEqual(core.lanes_of(state, owner), ["1"])
            clock.return_value += queue.GRACE - .1
            with queue.locked() as (state, _):
                self.assertIn(owner, state["jobs"])
            clock.return_value += .2
            with queue.locked() as (state, _):
                self.assertFalse(state["jobs"])

    def test_a_clock_that_was_set_back_stops_nothing(self):
        self.devices("first")
        with patch("time.time", return_value=time.time()) as clock:
            owner = self.join()
            queue.ready(owner, "1")
            with patch.object(queue, "started_at", return_value=None), queue.locked():
                pass   # it is dead, since now
            clock.return_value -= 3600
            waiter = self.join()
            with queue.locked() as (state, _):
                state["room"] = dict(ok=False, at=clock.return_value + 3600)
            for _ in range(2):
                with patch.object(queue, "started_at", side_effect=lambda pid: None), queue.locked() as (state, now):
                    state["jobs"].pop(waiter, None)
                    held = core.lanes_of(state, owner)
                clock.return_value += queue.ROOM_FOR + 1
            self.assertFalse(held)
            self.devices("first", "second")
            with queue.locked() as (state, now):
                self.assertTrue(queue.must_look(state, now))

    def test_low_memory_keeps_the_second_lane_idle(self):
        os.environ["IOS_SLIM_MEMORY"] = "12"
        first, second = self.join(), self.join()
        queue.ready(first, "1")
        self.assertIsNone(self.take(second))
        queue.done(first)
        self.assertEqual(self.take(second), ("1", "first"))

    def booted(self, *names):
        """simctl's list, with each name also the id. What gets shut down is in self.shut."""
        self.shut = []

        def run(command, **_):
            if "shutdown" in command:
                self.shut.append(command[-1])
            return SimpleNamespace(returncode=0, stdout=json.dumps(dict(devices=dict(ios=[dict(name=n, udid=n) for n in names]))))
        return patch("subprocess.run", side_effect=run)

    def test_one_timer_shuts_them_down_half_an_hour_after_the_last_job(self):
        (self.home / "config.json").write_text(json.dumps(dict(off=1800, lanes=1)))
        with patch("subprocess.Popen", return_value=SimpleNamespace(pid=os.getpid())) as timer, \
                self.booted("ios-slim 1", "iPhone 17"), patch.object(queue, "simulator", return_value="ios-slim 1"), \
                patch("time.time", return_value=time.time()) as clock:
            job = self.join()
            self.assertEqual(self.take(job), ("1", "ios-slim 1"))
            queue.ready(job, "1")
            waiting = self.join()
            self.assertEqual(timer.call_count, 1)
            clock.return_value += 1799
            queue.done(waiting)
            self.assertEqual(queue.off_now(), 1800)   # somebody has it
            queue.done(job)
            clock.return_value += 1
            self.assertEqual(queue.off_now(), 1800)   # not half an hour after the first one came
            self.assertFalse(self.shut)
            clock.return_value += 1800
            self.assertEqual(queue.off_now(), 0)
            self.assertEqual(self.shut, ["ios-slim 1"])   # and not the user's own
            self.join()
            self.assertEqual(timer.call_count, 2)

    def test_a_stopped_timer_is_replaced_when_a_job_ends(self):
        (self.home / "config.json").write_text(json.dumps(dict(off=60, lanes=1)))
        gone = SimpleNamespace(pid=os.getpid())
        with patch("subprocess.Popen", return_value=gone) as timer:
            job = self.join()
            with queue.locked() as (state, _):
                state["timer"]["started"] = "another process"
            queue.done(job)
            self.assertEqual(timer.call_count, 2)

    def test_a_job_killed_while_its_simulator_boots_leaves_none_behind(self):
        (self.home / "config.json").write_text(json.dumps(dict(off=60, lanes=1)))
        with patch("subprocess.Popen", return_value=SimpleNamespace(pid=os.getpid())), \
                self.booted("ios-slim 1"), patch.object(queue, "simulator", return_value="ios-slim 1"), \
                patch("time.time", return_value=time.time()) as clock:
            self.take(self.join())
            with patch.object(queue, "started_at", return_value=None):
                for step in (6, 6, 61):
                    clock.return_value += step
                    asked = queue.off_now()
            self.assertEqual((asked, self.shut), (0, ["ios-slim 1"]))

    def test_off_leaves_one_that_somebody_has_under_another_number(self):
        self.devices("ios-slim 2")
        job = self.join()
        self.assertEqual(self.take(job), ("1", "ios-slim 2"))
        (self.home / "config.json").write_text('{"off": 0}')   # its own again
        with self.booted("ios-slim 1", "ios-slim 2", "ios-slim 3", "iPhone 17"):
            queue.off()
        self.assertEqual(self.shut, ["ios-slim 3"])

    def test_off_leaves_one_that_was_given_out_just_now(self):
        (self.home / "config.json").write_text('{"off": 0}')
        self.join()   # and hasn't asked which it is
        with self.booted("ios-slim 1", "ios-slim 2"):
            queue.off()
        self.assertEqual(self.shut, ["ios-slim 2"])

    def test_off_leaves_the_users_own(self):
        self.devices("mine", "ios-slim 7")
        job = self.join()
        queue.ready(job, self.take(job)[0])
        queue.done(job)
        with self.booted("mine", "ios-slim 7"):
            queue.off()
        self.assertFalse(self.shut)
        with queue.locked() as (state, _):
            self.assertEqual(list(state["lanes"]), ["1"])   # still on

    def test_the_timer_leaves_named_simulators_alone(self):
        (self.home / "config.json").write_text(json.dumps(dict(off=60, devices=["mine"])))
        with self.booted("mine"):
            self.assertEqual(queue.off_now(), 0)
        self.assertFalse(self.shut)

    def test_a_start_time_learned_late_is_not_another_process(self):
        self.devices("only")
        with patch.object(queue, "started_at", return_value="unknown"):
            job = self.join()
        for _ in range(2):
            with patch("time.time", return_value=time.time() + 60), queue.locked() as (state, _):
                self.assertEqual(core.lanes_of(state, job), ["1"])

    def test_one_simulator_is_never_two_lanes(self):
        first, second = self.join(), self.join()
        self.assertEqual(self.take(first), ("1", "first"))
        queue.ready(first, "1")
        self.devices("second", "first")   # changed while somebody has it
        self.assertIsNone(self.take(second))
        with patch.object(queue, "ROOM_FOR", 1e9), patch("time.sleep"):   # a caller without an end to its patience goes on waiting
            asked = iter([False, False, True])
            self.assertIsNone(queue.wait(second, stop=lambda: next(asked)))
            self.assertRaises(StopIteration, next, asked)
        self.devices("first", "first")
        with self.assertRaisesRegex(SystemExit, "twice"):
            self.take(second)

    def test_a_lane_given_back_takes_its_request_with_it(self):
        suite = self.join(2)
        for _ in range(2):
            queue.ready(suite, self.take(suite)[0])
        self.join()
        self.assertEqual([p.name for p in self.project.glob("yield-*")], ["yield-2"])
        queue.give(suite, "2", broken=True)
        self.assertFalse(list(self.project.glob("yield-*")))

    def test_a_lane_that_answers_anothers_request_leaves_the_other_one(self):
        for back, still in (("1", "yield-2"), ("2", "yield-3")):
            with self.subTest(back=back):
                self.devices("first", "second", "third")
                suite = self.join(3)
                for _ in range(3):
                    queue.ready(suite, self.take(suite)[0])
                others = self.join(), self.join()
                self.assertEqual(sorted(p.name for p in self.project.glob("yield-*")), ["yield-2", "yield-3"])
                (self.project / "yield-3").unlink()   # read by the runner that is on lane `back`
                queue.give(suite, back)
                self.assertEqual([p.name for p in self.project.glob("yield-*")], [still])
                for job in (*others, suite):
                    queue.done(job)

    def test_a_request_can_be_said_again(self):
        self.devices("first", "second", "third")
        suite = self.join(3)
        for _ in range(3):
            queue.ready(suite, self.take(suite)[0])
        os.environ["IOS_SLIM_MEMORY"] = "12"   # only one may be busy
        with queue.locked():
            pass
        for back, then in (("1", ["yield-3"]), ("2", [])):
            request, = self.project.glob("yield-*")
            request.unlink()
            queue.give(suite, back)
            self.assertEqual([p.name for p in self.project.glob("yield-*")], then)

    def test_a_broken_lane_has_answered_nothing(self):
        self.devices("first", "second", "third")
        suite = self.join(3)
        for _ in range(3):
            queue.ready(suite, self.take(suite)[0])
        self.join(), self.join()
        (self.project / "yield-3").unlink()   # lane 1's runner is on its way
        queue.give(suite, "2", broken=True)
        self.assertFalse(list(self.project.glob("yield-*")))

    def test_run_passes_lane_and_exit_code(self):
        p = self.start(*FAKE_RUN, "/bin/sh", "-c", 'echo "$IOS_SLIM_LANE:$SIM_UDID:$1"; exit 7', "sh", "--json",
                       PYTHONPATH=str(ROOT))
        out, _ = p.communicate(timeout=60)
        self.assertEqual((p.returncode, out.strip()), (7, "1:first:--json"))
        self.assertFalse(json.loads(Path(queue.STATE).read_text())["jobs"])


# The leaf outlives its parent on TERM. Exercise escalation on the kill -9 path.
TREE = """
import os, signal, sys, time
pids = [*sys.argv[2:], str(os.getpid())]
if len(pids) < 3:
    os.posix_spawn(sys.executable, [sys.executable, "-S", "-c", sys.argv[1], sys.argv[1], *pids], os.environ)
else:
    def leave(*_):
        time.sleep(.2)
        sys.exit(0)
    signal.signal(signal.SIGTERM, signal.SIG_IGN if os.environ["STUBBORN"] else leave)
    print(*pids, flush=True)
time.sleep(20)
"""


@mac
class Interrupted(Sandbox):
    def interrupt(self, sig):
        self.devices("only")
        p = self.start(*FAKE_RUN, sys.executable, "-S", "-c", TREE, TREE, PYTHONPATH=str(ROOT),
                       STUBBORN="yes" if sig == signal.SIGKILL else "")
        self.assertTrue(select.select([p.stdout], [], [], 10)[0], "command tree did not start")
        ready = p.stdout.readline().strip()
        self.assertRegex(ready, r"^\d+ \d+ \d+$")
        pids = list(map(int, ready.split()))
        started = {pid: queue.started_at(pid) for pid in pids}
        try:
            self.assertTrue(all(started.values()))
            waiting = queue.join(os.getpid(), 1, "next")
            self.assertIsNone(queue.wait(waiting, stop=lambda: True))
            start = time.monotonic()
            p.send_signal(sig)

            def gone():
                p.poll()
                with queue.locked() as (state, _):
                    pass
                live = [pid for pid in pids if queue.started_at(pid)]
                if live:
                    self.assertFalse(core.lanes_of(state, waiting), f"lent while {live} still running")
                return not live

            until(gone, 3)
            self.assertLess(time.monotonic() - start, 3)
            p.wait(timeout=3)
            # The kernel, not a finally block, may have ended the caller. Advance only after checking the tree.
            with queue.locked():
                pass
            with patch("time.time", return_value=time.time() + queue.GRACE + 1):
                with queue.locked():
                    pass
                self.assertEqual(queue.wait(waiting, stop=lambda: True), ("1", "only"))
        finally:
            for pid in pids:
                if started[pid] and queue.started_at(pid) == started[pid]:
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(pid, signal.SIGKILL)

    def test_killing_the_command_ends_what_it_started(self):
        p = self.start(*FAKE_RUN, sys.executable, "-S", "-c", TREE, TREE, PYTHONPATH=str(ROOT), STUBBORN="")
        self.assertTrue(select.select([p.stdout], [], [], 10)[0])
        command, *rest = map(int, p.stdout.readline().split())
        os.kill(command, signal.SIGKILL)
        self.assertEqual(p.wait(timeout=6), 137)
        self.assertEqual([queue.started_at(pid) for pid in rest], [None, None])

    def test_kill(self):
        self.interrupt(signal.SIGKILL)

    def test_interrupt(self):
        self.interrupt(signal.SIGINT)

    def test_terminate(self):
        self.interrupt(signal.SIGTERM)
