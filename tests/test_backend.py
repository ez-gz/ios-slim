import os, re, time
from unittest.mock import patch

from ios_slim import backend, child
from support import Command, Sandbox, mac, until


class TestBackend(Command):
    def test_pass_and_lane_hook(self):
        hook = 'echo "LANE=$IOS_SLIM_LANE:$SIM_UDID" >> "$IOS_SLIM_ENV"'
        self.settings(lane={"up": hook})
        result, out = self.finish(self.launch("pass", "UI"))
        self.assertIn("2 passed, 0 failed", out)
        self.assertEqual(set(result["tests"]), {"UI/Alpha/testOne", "UI/Alpha/testTwo"})
        ui = self.calls()[0]["data"]["UI"]
        for key in ("EnvironmentVariables", "TestingEnvironmentVariables", "UITargetAppEnvironmentVariables"):
            self.assertEqual(ui[key]["LANE"], "1:first")
        self.assertTrue(ui["TestingEnvironmentVariables"]["DYLD_INSERT_LIBRARIES"].endswith("libios-slim-runner.dylib:/existing"))

    def test_a_failed_lane_up_names_its_log(self):
        self.settings(lane={"up": "echo first; echo no database; exit 7"})
        out = self.ends(self.launch("pass", "UI"), 2, self.THREE)
        failure = r"lane\.up failed \(exit code 7\): first\nno database\nAll of it: (\.ios-slim/runs/\S+/lane-1\.env\.log)\n"
        path, = set(re.findall(failure, out))
        self.assertEqual((self.project / path).read_text(), "first\nno database\n")

    def test_a_request_that_the_test_did_not_wait_for_counts(self):
        self.settings(request="/bin/sleep .5; echo oops; exit 1; :")
        _, out = self.finish(self.launch("asks", "UI"), 1)
        self.assertIn("PROBLEM request load failed: oops\n", out)
        self.settings(request='echo $$ > "$HOME/pid"; exec /bin/sleep 30; :')
        _, out = self.finish(self.launch("asks", "UI", LATE=".5"), 1)
        self.assertRegex(out, r"PROBLEM request load was still going 0\.5 s after the tests.*\n")
        self.assertRaises(ProcessLookupError, os.kill, int((self.home / "pid").read_text()), 0)

    def test_a_request_that_waited_for_another_counts_too(self):
        self.settings(request='f() { [ $1 = last ] || exec /bin/sleep .5; echo oops; exit 1; }; f')
        _, out = self.finish(self.launch("asks-twice", "UI"), 1)
        self.assertIn("PROBLEM request last failed: oops\n", out)

    def test_all_requests_together_have_so_long_after_the_tests(self):
        with self.assertRaisesRegex(RuntimeError, "longer than 9 s"):
            child.run(["/bin/sleep", "5"], timeout=9, after=[time.monotonic() - 8.9])

    def test_a_request_that_breaks_the_answering_is_a_problem(self):
        self.settings(request=r"printf '\377'; :")
        _, out = self.finish(self.launch("asks", "UI"), 1)
        self.assertIn("PROBLEM lane 1: UnicodeDecodeError", out)

    def test_a_lane_up_that_takes_too_long_is_named_too(self):
        hook = {"up": "echo waiting; /bin/sleep 30"}
        timeout = r"lane\.up failed \(it took longer than 3 s\): waiting\nAll of it: lane-1\.env\.log"
        with patch.object(backend, "SETUP", 3), self.assertRaisesRegex(RuntimeError, timeout):
            backend.up(str(self.project), str(self.project), hook, {"IOS_SLIM_LANE": "1"})


class Parts(Sandbox):
    @mac
    def test_a_failed_request_replies_and_fails_the_run(self):
        folder = self.base / "scratch" / "first"
        request, reply = folder / "host.request", folder / "host.ack"
        folder.mkdir(parents=True, exist_ok=True)
        request.write_text("of a stopped run")
        backend.forget("first")
        self.assertFalse(request.exists())
        request.write_text("one\nopen\ntwo words")   # it is there before `answer` starts, and the tests are over
        problems, ended = [], [time.monotonic()]
        command = 'answer() { echo "$IOS_SLIM_LANE:$2"; echo "no data" >&2; exit 1; }; answer'
        backend.answer(str(self.project), command, "first", {"IOS_SLIM_LANE": "2"}, ended, problems)
        self.assertEqual(reply.read_text(), "one\nfailed\n2:two words\n")
        self.assertEqual(problems, ["request open two words failed: no data"])
        self.assertFalse(request.exists())

    @mac
    def test_a_new_up_waits_for_a_down_that_has_begun(self):
        self.tool("git", "exit 1")
        os.environ["PATH"] += ":/bin:/usr/bin"
        order = self.project / "order"
        lane = {"idle": 0, "down": "echo down > order; sleep 1; echo stopped >> order", "up": "echo up >> order"}
        backend.down_when_idle(str(self.project), "2", "id", lane)
        until(order.exists)
        backend.up(str(self.project), str(self.project), lane, {"IOS_SLIM_LANE": "2"})
        self.assertEqual(order.read_text().split(), ["down", "stopped", "up"])

    @mac
    def test_a_use_is_on_record_until_lane_down_runs(self):
        self.tool("git", "exit 1")
        os.environ["PATH"] += ":/bin:/usr/bin"
        used = lambda: [p.read_text().split(" ", 1)[1] for p in self.home.glob("lane-2-*.used")]
        lane = {"down": 'echo "$IOS_SLIM_LANE" >> down', "idle": 1}
        backend.down_when_idle(str(self.project), "2", "id", lane)
        backend.down_when_idle(str(self.project), "2", "id", lane)   # used again: the first one has nothing to do
        self.assertEqual(used(), [str(self.project)])
        until((self.project / "down").exists)
        self.assertEqual(used(), [])
        time.sleep(.2)
        self.assertEqual((self.project / "down").read_text(), "2\n")
