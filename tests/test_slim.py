import concurrent.futures, io, json, os, plistlib, signal, subprocess, threading, time
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from ios_slim import queue, slim
from support import ROOT, Sandbox, until


class Slim(Sandbox):
    def test_scroll_checks_the_subclass_before_reading_its_speed(self):
        source = (ROOT / "inject/app/Touches.swift").read_text()
        before, _, _ = source.partition("scroll.value(forKey:")
        self.assertIn("type(of: scroll).accessInstanceVariablesDirectly", before)

    def setUp(self):
        super().setUp()
        self.store = self.home / "disabled.plist"
        self.boots, self.stopped, self.state = [], [], (False, False)
        self.name = "personal"
        self.devices()
        for p in (patch.object(slim, "_store", return_value=str(self.store)), patch.object(slim, "simctl", self.simctl)):
            p.start()
            self.addCleanup(p.stop)

    def simctl(self, command, *args, **kw):
        if command == "list":
            booted, new = self.state
            data = self.home / ("new" if new else "used")
            if not new:
                (data / "Library/SpringBoard").mkdir(parents=True, exist_ok=True)
            if not isinstance(booted, str):
                booted = "Booted" if booted else "Shutdown"
            device = dict(udid="first", name=self.name, state=booted, dataPath=str(data))
            return SimpleNamespace(stdout=json.dumps(dict(devices=dict(ios=[device]))))
        if command == "bootstatus":
            self.boots.append(plistlib.loads(self.store.read_bytes()))
        if command == "shutdown":
            self.boots.append("off")
        if "bootout" in args:
            self.stopped.append(args[-1].split("/")[-1])
        return SimpleNamespace(returncode=0, stdout=self.launchctl)

    launchctl = "services = {\n  1 running com.apple.assistantd\n  2 running com.apple.newsd\n  0 - com.apple.homed\n}"

    def said(self, *arguments):
        with redirect_stdout(io.StringIO()) as out:
            slim.main(["first", *arguments])
        return out.getvalue()

    def test_what_is_really_off_is_counted(self):
        count = len(slim.labels())
        self.assertIn(f"simulator: {count - 3} of {count} services off; "
                      "still on: com.apple.assistantd, com.apple.homed, com.apple.newsd\n", self.said())
        self.assertCountEqual(self.stopped, ["com.apple.assistantd", "com.apple.newsd"] * 2)   # homed doesn't run
        self.assertIn("isn't on it stays off", self.said("--undo"))
        for self.launchctl in ("", "services = {\n  assistantd: on\n}"):
            text = self.said()
            self.assertIn("can't read which iOS services are on", text)
            self.assertIn("how many are, can't be read", text)

    def test_managed_simulators_are_left_alone_even_when_free(self):
        for self.name, devices in [("ios-slim 1", []), ("personal", ["first"])]:
            self.devices(*devices)
            for undo in ([], ["--undo"]):
                with self.assertRaisesRegex(queue.Refused, "--without slim"):
                    self.said(*undo)
        self.assertFalse(self.boots)
        os.environ["SIM_UDID"] = "first"
        self.assertIn("services off", self.said())

    def test_bad_keep_does_not_break_other_projects(self):
        path = self.home / "keep.json"
        path.write_text('["wallet", "old", "com.apple.newsd"]')
        with self.assertRaisesRegex(SystemExit, "walet.*--list"):
            slim.shared_keep(["walet"])
        self.assertNotIn("walet", path.read_text())
        self.assertEqual(slim.shared_keep([]), ["com.apple.newsd", "wallet"])

    def test_a_new_simulator_boots_once_with_everything_on(self):
        self.state = (False, True)
        slim.boot("first")
        full, off, slimmed = self.boots
        self.assertFalse(any(full.values()))
        self.assertEqual(off, "off")
        self.assertTrue(slimmed["com.apple.diagnosticd"] and slimmed["com.apple.assistantd"])
        self.assertIn("com.apple.newsd", self.stopped)

    def test_one_that_somebody_was_stopped_while_booting_is_waited_for(self):
        self.store.write_bytes(plistlib.dumps({label: False for label in slim.labels()}))   # its first boot
        self.state = ("Booting", False)
        slim.boot("first")
        full, off, slimmed = self.boots
        self.assertEqual((any(full.values()), off, slimmed["com.apple.newsd"]), (False, "off", True))

    def test_two_boot_at_a_time(self):
        together, most, lock = [], [], threading.Lock()

        def boot(udid):
            with lock:
                together.append(udid)
                most.append(len(together))
            time.sleep(0.1)
            with lock:
                together.remove(udid)
            if udid == "0":
                raise BlockingIOError("no more processes")
        with patch.object(slim, "_boot", boot), concurrent.futures.ThreadPoolExecutor(6) as pool:
            boots = [pool.submit(slim._wait_booted, str(n)) for n in range(6)]
        self.assertIsInstance(boots[0].exception(), BlockingIOError)
        self.assertEqual([b.exception() for b in boots[1:]], [None] * 5)
        self.assertEqual((len(most), max(most)), (6, 2))

    def test_a_boot_ends_with_its_run(self):
        self.tool("xcrun", 'echo $$ > "$HOME/pid"; exec /bin/sleep 30')
        p = self.start("-c", "from ios_slim import slim; slim._wait_booted('first')", PYTHONPATH=str(ROOT))
        until(lambda: (self.home / "pid").exists() and (self.home / "pid").read_text())
        p.send_signal(signal.SIGKILL)
        until(lambda: not queue.started_at(int((self.home / "pid").read_text())), 4)

    def test_what_a_reset_makes_of_launch_arguments_is_what_foundation_does(self):
        source = (ROOT / "inject/app/Session.swift").read_text()
        parser = source[source.index("private static func domain("):].partition("\n    }\n")[0]
        (self.base / "main.swift").write_text("import Foundation\nenum Session {\n" + parser.replace("private ", "", 1) + "\n}\n}\n" + """
            let real = UserDefaults.standard.volatileDomain(forName: UserDefaults.argumentDomain)
            print(NSDictionary(dictionary: real).isEqual(to: Session.domain(Array(CommandLine.arguments.dropFirst()))), real.count)""")
        env = {k: v for k, v in os.environ.items() if k != "PATH"}
        compile_swift = ["/usr/bin/xcrun", "--sdk", "macosx", "swiftc", "-swift-version", "5", "main.swift", "-o", "main"]
        subprocess.run(compile_swift, cwd=self.base, check=True, env=env)
        for given, count in (("-balance -1", 0), ("-a -1 x", 1), ("-a -b c", 1), ("--a b", 1), ("-a {x=1;} -b (1,2)", 2),
                             ("-a x=1;", 1), ("-a {x", 0), ("-a 'q'", 1), ("-a 1.5 b -c d", 2)):
            said = subprocess.run([self.base / "main", *given.split()], capture_output=True, text=True).stdout
            self.assertEqual(said, f"true {count}\n", given)

    def test_an_erased_one_too_though_it_has_its_old_list(self):
        slim.boot("first")
        self.boots.clear()
        self.state = (False, True)
        slim.boot("first")
        full, off, slimmed = self.boots
        self.assertFalse(any(full.values()))
        self.assertTrue(slimmed["com.apple.newsd"])

    def test_one_that_has_booted_before_boots_once(self):
        slim.boot("first")
        self.assertEqual(len(self.boots), 1)
        self.state = (True, False)
        slim.boot("first")   # booted and slim already
        self.assertEqual(len(self.boots), 1)

    def test_what_ios_turns_on_again_by_itself_costs_no_restart(self):
        slim.boot("first")
        self.state = (True, False)
        store = plistlib.loads(self.store.read_bytes())
        self.store.write_bytes(plistlib.dumps({**store, "com.apple.newsd": False, "com.apple.homed": False}))
        self.stopped.clear()
        slim.boot("first")
        self.assertEqual(len(self.boots), 1)
        self.assertIn("com.apple.newsd", self.stopped)
        slim.boot("first", keep=["mail"])   # what a project needs does
        self.assertEqual(self.boots[1], "off")
        self.assertFalse(self.boots[2]["com.apple.email.maild"])

    def test_a_new_one_that_stays_full_boots_once(self):
        self.state = (False, True)
        slim.boot("first", slim=False)
        self.assertEqual(len(self.boots), 1)

    def test_slim_and_undo_preserve_other_services(self):
        self.store.write_bytes(plistlib.dumps({"other.service": True}))
        slim.boot("first")
        slim.boot("first", slim=False)
        self.assertEqual([b.get("other.service") for b in self.boots], [True, True])
        self.assertEqual([b["com.apple.newsd"] for b in self.boots], [True, False])

    def test_unreadable_plist_is_left_alone(self):
        self.store.write_bytes(b"unknown format")
        with self.assertRaisesRegex(RuntimeError, "leaves it alone"):
            slim.boot("first")
        self.assertEqual(self.store.read_bytes(), b"unknown format")
        self.assertFalse(self.boots)

    def test_an_extension_can_be_the_only_user_of_a_service(self):
        app = self.project / "Example.app"
        extension = app / "PlugIns" / "My Widget.appex"
        extension.mkdir(parents=True)
        (extension / "My Widget").touch()
        self.tool("otool", "echo /Frameworks/HealthKit.framework/HealthKit")
        self.assertEqual(slim.needs(str(app)), ["health", "widgets"])

    def test_frameworks_and_other_projects_needs_are_kept(self):
        app = self.project / "Example.app"
        (app / "PlugIns" / "Widget.appex").mkdir(parents=True)
        (app / "Example.debug.dylib").touch()
        self.tool("otool", "echo /Frameworks/HealthKit.framework/HealthKit")
        slim.shared_keep(["wallet"])
        slim.boot("first", slim.shared_keep(slim.needs(str(app))))
        for service in ("healthd", "passd", "chronod"):
            self.assertFalse(self.boots[0]["com.apple." + service])
        self.assertTrue(self.boots[0]["com.apple.newsd"])
