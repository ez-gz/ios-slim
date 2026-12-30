import io, os, signal, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from threading import Barrier
from unittest.mock import patch

from ios_slim import build, cli, machine, queue
from support import ROOT, Sandbox


class Guards(Sandbox):
    def reading(self, **changes):
        return dict(dict(cpu_idle=8, mem_free=20, frozen_s=0, pressure=1, lag_ms=10, swap_mb_s=0, load1=10), **changes)

    @patch.object(machine, "sysctl_int", {"hw.optional.arm64": 1}.get)
    def test_check_and_doctor_agree_on_room_but_busy_does_not_fail_doctor(self):
        self.tool("xcodebuild", "echo Xcode")
        self.tool("xcrun", """echo '{"devices":{"ios":[{"name":"personal","state":"Booted","udid":"other"}]},
            "runtimes":[{"name":"iOS 26","version":"26","identifier":"runtime.iOS-26","isAvailable":true,
            "supportedDeviceTypes":[{"name":"iPhone 17"}]}]}'""")
        (self.home / "config.json").write_text('{"lanes":2}')
        for n in range(4):
            machine.log_hang(f"stopped the test run: reason {n}", [])
        machine.log_hang("an old note", [])
        for idle, free, code, why in [(8, 20, 0, "would open"), (7, 20, 0, "need 8%"), (8, 19, 0, "need 20%"),
                                      (8, 9, 1, "need 10%")]:
            reading = self.reading(cpu_idle=idle, mem_free=free)
            with self.subTest(idle=idle, free=free), patch.object(machine, "reading", return_value=reading), \
                    patch.object(build, "libraries", return_value=None), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.doctor(), code)
                text = out.getvalue()
                self.assertIn(why, text)
                self.assertIn("1 other booted simulators: personal", text)
                self.assertIn("iPhone 17 on iOS 26", text)
                self.assertEqual(text.count("stopped the test run"), 3)
                self.assertNotIn("reason 0", text)
                self.assertIn("reason 3", text)
                self.assertIn("the skill for agents is missing or old: ios-slim install", text)
                self.assertEqual("WRONG" in text, bool(code))
                with patch.object(machine, "read_once", machine.reading), patch("os._exit", side_effect=SystemExit) as exit:
                    with self.assertRaises(SystemExit):
                        machine.main(["--check"])
                    exit.assert_called_once_with(3 if code else int(why != "would open"))

    def test_how_many_more_fit(self):
        for idle, free, memory, fit in [(8, 20, 32, 1), (95, 80, 32, 4), (50, 80, 32, 2), (95, 30, 32, 2), (95, 80, 8, 3)]:
            with self.subTest(idle=idle, free=free, memory=memory), patch.object(machine, "sysctl_int", return_value=memory << 30):
                self.assertEqual(machine.fits(self.reading(cpu_idle=idle, mem_free=free), 8, 20, 4), fit)

    def test_an_intel_mac_is_told(self):
        with patch.object(machine, "sysctl_int", return_value=0), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.doctor(), 1)
        self.assertRegex(out.getvalue(), r"\AWRONG a Mac with Apple silicon\n +ios-slim doesn't support Intel Macs.*\n\Z")

    @patch.object(machine, "sysctl_int", {"hw.optional.arm64": 1}.get)
    def test_missing_xcode_and_unwritable_folder_have_fixes(self):
        with patch.object(machine, "reading", return_value=self.reading()), \
                patch("ios_slim.config.scratch", side_effect=PermissionError(13, "denied", "scratch")), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.doctor(), 1)
        self.assertIn("ask the user to run: sudo xcode-select", out.getvalue())
        self.assertIn("this shell is sandboxed", out.getvalue())
        self.assertEqual(out.getvalue().count("WRONG"), 2)

    @patch.object(machine, "sysctl_int", {"hw.optional.arm64": 1}.get)
    def test_doctor_checks_named_devices_the_queue_cap_and_frozen_processes(self):
        self.tool("xcodebuild", "echo Xcode")
        self.tool("xcrun", """echo '{"devices":{"runtime.iOS-26":[{"name":"phone","state":"Booted","udid":"first"},
            {"name":"tablet","state":"Shutdown","udid":"second"}]},
            "runtimes":[{"name":"iOS 26","identifier":"runtime.iOS-26","isAvailable":true}]}'""")
        os.environ["IOS_SLIM_MEMORY"] = "12"
        job = queue.join(os.getpid(), 1, "testing")
        queue.ready(job, "1")
        with patch.object(build, "libraries", return_value="built"), patch.object(machine, "reading") as read:
            read.return_value = self.reading()
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.doctor(), 0)
                self.assertIn("memory is short (12% free)", out.getvalue())
                self.assertIn("phone on iOS 26", out.getvalue())
            read.return_value = self.reading(frozen_s=21, frozen_pid=123, frozen_name="stuck")
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.doctor(), 1)
                self.assertIn("Tell the user now: save your work", out.getvalue())
            self.devices("first", "gone")
            read.return_value = self.reading()
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.doctor(), 1)
                self.assertIn("missing gone", out.getvalue())

    @patch("os.getppid", return_value=123)
    def test_watch_leaves_the_verdict_to_the_runner(self, parent):
        with patch.object(machine, "Meter") as meter, patch.object(machine, "ended", return_value=False), \
                patch("os.kill") as kill, patch("os._exit", side_effect=SystemExit), redirect_stdout(io.StringIO()) as out:
            meter.return_value.read.return_value = self.reading(pressure=machine.CRITICAL)
            with self.assertRaises(SystemExit):
                machine.main(["--watch", "123"])
            kill.assert_called_once_with(123, signal.SIGTERM)
            self.assertEqual(meter.return_value.read.call_count, machine.STRIKES)
            self.assertEqual(out.getvalue(), "stopped this run to protect the Mac: macOS reports critical memory pressure. "
                             "Don't start it again until \"ios-slim doctor\" exits 0.\n")

    @patch("os.getppid", return_value=123)
    def test_a_full_disk_does_not_disarm_the_guard(self, parent):
        with patch.object(machine, "Meter") as meter, patch.object(machine, "ended", return_value=False), patch("os.kill") as kill, \
                patch.object(machine, "HANGS", str(self.base / "nowhere/hangs.jsonl")), \
                patch("os._exit", side_effect=SystemExit), redirect_stdout(io.StringIO()) as out:
            meter.return_value.read.return_value = self.reading(pressure=machine.CRITICAL)
            with self.assertRaises(SystemExit):
                machine.main(["--watch", "123"])
        kill.assert_called_once_with(123, signal.SIGTERM)
        self.assertIn("stopped this run to protect the Mac", out.getvalue())

    def test_watch_does_not_stop_a_reused_pid(self):
        with patch.object(machine, "Meter") as meter, patch.object(machine, "ended", return_value=False), \
                patch("os.getppid", side_effect=[123] * machine.STRIKES + [1]), patch("os.kill") as kill, \
                patch("os._exit", side_effect=SystemExit), redirect_stdout(io.StringIO()):
            meter.return_value.read.return_value = self.reading(pressure=machine.CRITICAL)
            with self.assertRaises(SystemExit):
                machine.main(["--watch", "123"])
            kill.assert_not_called()

    @patch("time.time", return_value=1000)
    def test_one_guard_stops_then_waits_thirty_seconds(self, clock):
        ready = Barrier(2, timeout=3)

        def guard(_):
            ready.wait()
            return machine.mine_to_stop()

        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(guard, range(2)), [True, False])
        clock.return_value += 29
        self.assertFalse(machine.mine_to_stop())
        clock.return_value += 1
        self.assertTrue(machine.mine_to_stop())
        clock.return_value -= 3600
        self.assertTrue(machine.mine_to_stop(), "the clock was set back")

    @patch("time.monotonic", return_value=100)
    def test_late_answer_is_not_the_next_probes_result(self, clock):
        # Play the probe through its two pipes, without forking or measuring real latency.
        bird = machine.Canary.__new__(machine.Canary)
        ask, bird.ask = os.pipe()
        bird.answer, answer = os.pipe()
        for fd in (ask, bird.ask, bird.answer, answer):
            self.addCleanup(os.close, fd)
        os.set_blocking(ask, False)
        bird.asked = None
        self.assertEqual(bird.ping(0), (0, True))
        self.assertEqual(os.read(ask, 1), b".")
        clock.return_value += 30
        self.assertEqual(bird.ping(0), (30, True))
        os.write(answer, b".")
        self.assertEqual(bird.ping(0), (0, True))
        self.assertEqual(os.read(ask, 10), b".")

    def test_a_process_that_nobody_collected_has_ended(self):
        p = subprocess.Popen(["/bin/sleep", "20"])
        self.addCleanup(p.wait)
        self.assertFalse(machine.ended(p.pid, 0))
        p.kill()
        self.assertTrue(machine.ended(p.pid, 5))   # not waited for: its pid is still there
        os.kill(p.pid, 0)

    def test_no_process_can_start_when_the_guard_is_needed_most(self):
        with patch("subprocess.run", side_effect=BlockingIOError(35, "Resource temporarily unavailable")):
            self.assertEqual(machine.swapped_out(7), 7)

    def test_the_mac_itself_is_read(self):
        with patch.dict(os.environ, PATH="/usr/bin:/usr/sbin"), ThreadPoolExecutor(1) as pool:   # with a thread about, as in `doctor`
            pool.submit(int).result()
            self.assertIn("% idle, memory ", machine.line(machine.reading()))

    def test_a_stuck_probe_does_not_keep_the_reader_waiting(self):
        code = ("import os, time; from ios_slim import machine; machine.Canary(lambda _: time.sleep(20)); "
                "print('read', flush=True); os._exit(0)")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout, "read\n", out.stderr)
