import fcntl, io, json, os, signal, stat
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from ios_slim import backend, cli, config, install, machine, queue
from support import Sandbox, mac


class Install(Sandbox):
    def setUp(self):
        super().setUp()
        self.user = self.base / "user"
        self.user.mkdir()
        os.environ["HOME"] = str(self.user)
        self.link = self.user / ".local/bin/ios-slim"
        self.skill = self.user / ".agents/skills/ios-simulator-tests/SKILL.md"
        self.claude = self.user / ".claude/skills/ios-simulator-tests/SKILL.md"
        source = self.base / "SKILL.md"
        source.write_text("---\nname: ios-simulator-tests\n---\nios-slim Run iOS tests.\n")
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(install, "SKILL", source))
        stack.enter_context(patch.object(queue, "SERVICES", str(self.base / "SimDevice.")))
        stack.enter_context(redirect_stdout(io.StringIO()))
        self.doctor = Mock(return_value=0)
        self.tool("xcrun", """case "$2" in
          list) echo '{"devices":{"ios":[{"name":"ios-slim 1","udid":"first"},{"name":"ios-slim 2","udid":"made"},
               {"name":"ios-slim 2 copy","udid":"not-ours"},{"name":"iPhone","udid":"other"}]}}' ;;
          delete) echo "$3" >> "$HOME/deleted" ;;
          *) exit 1 ;;
        esac""")

    def test_fresh_home_and_second_run(self):
        self.doctor.side_effect = lambda: print("doctor done") or 1
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(install.install(self.doctor), 1)
        self.assertRegex(out.getvalue(), rf'doctor done\n.*{self.link}.*~/.zshenv:\nexport PATH="\$HOME/.local/bin:\$PATH"\n\Z')
        self.assertIn("run iOS tests with `ios-slim test`", out.getvalue())
        self.assertFalse((self.user / ".zshenv").exists())
        self.assertEqual(self.link.resolve(), install.COMMAND)
        self.assertFalse(self.claude.exists())
        self.assertTrue(install.current())
        (self.user / ".claude").mkdir()
        self.assertFalse(install.current())
        os.environ["PATH"] += ":" + str(self.link.parent)
        install.install(self.doctor)
        self.assertTrue(install.current())
        self.assertEqual(self.claude.read_bytes(), self.skill.read_bytes())
        self.skill.write_text("---\nname: ios-simulator-tests\n---\nold ios-slim")
        self.assertFalse(install.current())
        install.install(self.doctor)
        self.assertTrue(install.current())
        self.assertEqual(self.doctor.call_count, 3)

    @patch.object(machine, "sysctl_int", {"hw.optional.arm64": 1}.get)
    def test_foreign_file_and_skill(self):
        self.link.parent.mkdir(parents=True)
        self.link.write_text("keep")
        self.skill.parent.mkdir(parents=True)
        self.skill.write_text("---\nname: foreign\n---\nname: ios-simulator-tests\n")
        with redirect_stdout(io.StringIO()) as out:
            install.install(self.doctor)
        with patch.object(machine, "reading", return_value=dict(cpu_idle=20, mem_free=50, pressure=1, frozen_s=0,
                                                              lag_ms=10, swap_mb_s=0, load1=1)), redirect_stdout(io.StringIO()) as doctor:
            cli.doctor()
        for text in (out.getvalue(), doctor.getvalue()):
            for path in (self.link, self.skill):
                self.assertIn(f"not replacing {path}; move it aside and run `{install.COMMAND} install` again", text)
            self.assertNotIn("missing or old: ios-slim install", text)
        self.assertIn(f"use `{install.COMMAND}` in this shell", out.getvalue())
        install.uninstall()
        self.assertEqual(self.link.read_text(), "keep")
        self.assertIn("name: foreign", self.skill.read_text())

    def test_your_own_skill_of_the_same_name_stays(self):
        self.skill.parent.mkdir(parents=True)
        mine = "---\nname: ios-simulator-tests\n---\nMy instructions"
        self.skill.write_text(mine)
        install.install(self.doctor)
        install.uninstall()
        self.assertEqual(self.skill.read_text(), mine)

    def test_uninstall_leaves_another_clone_alone(self):
        other = self.base / "other/ios-slim"
        other.parent.mkdir()
        other.write_text("")
        self.link.parent.mkdir(parents=True)
        self.link.symlink_to(other)
        with patch.dict(os.environ):
            os.environ.pop("IOS_SLIM_HOME", None)
            with self.assertRaisesRegex(queue.Refused, f"run `{other.resolve()} uninstall`"):
                install.uninstall()
        self.assertFalse((self.user / "deleted").exists())

    def test_another_command_on_path(self):
        self.tool("ios-slim", "exit 1")
        with redirect_stdout(io.StringIO()) as out:
            install.install(self.doctor)
        self.assertIn(f"not replacing {self.bin / 'ios-slim'}; move it aside", out.getvalue())

    def test_file_in_place_of_skill_folder(self):
        self.skill.parent.parent.mkdir(parents=True)
        self.skill.parent.write_text("keep")
        with redirect_stdout(io.StringIO()) as out:
            install.install(self.doctor)
        self.assertIn(f"not replacing {self.skill.parent}; move it aside", out.getvalue())
        self.assertEqual(self.skill.parent.read_text(), "keep")

    def test_broken_link_and_another_clone(self):
        self.link.parent.mkdir(parents=True)
        other = self.base / "ios-slim"
        self.link.symlink_to(other)
        install.install(self.doctor)
        self.assertEqual(self.link.resolve(), install.COMMAND)
        self.link.unlink()
        other.touch()
        self.link.symlink_to(other)
        install.uninstall()
        self.assertEqual(self.link.resolve(), other)
        self.assertTrue(self.skill.is_file())

    def test_uninstall_waits_for_a_lane_down_that_is_still_to_run(self):
        self.tool("git", "exit 1")
        used, _ = backend.use(str(self.project), "2")
        with self.assertRaisesRegex(queue.Refused, rf"`lane.down` of {self.project} .*IOS_SLIM_LANE=2, delete {used}"):
            install.uninstall()
        self.assertFalse((self.user / "deleted").exists())
        os.remove(used)
        install.uninstall()
        self.assertTrue((self.user / "deleted").exists())

    def test_uninstall_cleans_what_runs_wrote(self):
        (self.user / ".claude").mkdir()
        install.install(self.doctor)
        with queue.take_turn("build"):
            pass
        with queue.locked() as (state, _):
            state["timer"] = dict(pid=123, started="then")
        for name in ("keep.json", "hangs.jsonl", "stopped", "lane-2-abcdef123456.used",
                     "lane-3-abcdef123456.used.down", "times/abcdef123456.json",
                     "lib/0123456789abcdef/checked.json", "lib/0123456789abcdef/libios-slim-app.dylib", ".compiled/cache",
                     "times/unrelated.json", "notes", "turn-notes"):
            path = self.home / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
        root = Path(config.SCRATCH)
        for name in ("first", "made"):
            (Path(config.scratch(name)) / "changes").touch()
            (self.base / f"SimDevice.{name}").mkdir()
        with patch.object(queue, "started_at", return_value="then"), patch("os.killpg") as stop:
            install.uninstall()
            stop.assert_called_once_with(123, signal.SIGTERM)
        self.assertEqual((self.user / "deleted").read_text(), "made\n")
        self.assertEqual([p.name for p in self.base.glob("SimDevice.*")], ["SimDevice.first"])   # in "devices": the user's
        for path in (self.skill.parent, self.claude.parent, root):
            self.assertFalse(path.exists())
        self.assertFalse(self.link.is_symlink())
        self.assertCountEqual([str(p.relative_to(self.home)) for p in self.home.rglob("*")],
                              ["config.json", "notes", "turn-notes", "times", "times/unrelated.json"])

    def test_uninstall_removes_an_empty_home_but_leaves_unrelated_scratch(self):
        (self.home / "config.json").unlink()
        another = Path(config.scratch("SOME-SIMULATOR"))   # of a queue with another IOS_SLIM_HOME
        install.uninstall()
        self.assertFalse(self.home.exists())
        self.assertTrue(another.is_dir())

    @mac
    def test_uninstall_refuses_while_busy(self):
        install.install(self.doctor)
        job = queue.join(os.getpid(), 1, "tests")
        with self.assertRaisesRegex(queue.Refused, "running"):
            install.uninstall()
        self.assertTrue(self.link.is_symlink())
        self.assertFalse((self.user / "deleted").exists())
        with queue.locked() as (state, _):
            self.assertIn(job, state["jobs"])

    def test_uninstall_refuses_during_build_and_does_not_stop_a_reused_pid(self):
        with queue.locked() as (state, _):
            state["timer"] = dict(pid=123, started="then")
        with queue.take_turn("build"), self.assertRaisesRegex(queue.Refused, "in use"):
            install.uninstall()
        with patch.object(queue, "started_at", return_value="later"), patch("os.killpg") as stop:
            install.uninstall()
            stop.assert_not_called()

    def test_turn_stays_locked_until_removed(self):
        with queue.take_turn("build") as turn:
            path = Path(turn.name)
        unlink = Path.unlink

        def remove(file):
            if file == path:
                with file.open() as other, self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            unlink(file)
        with patch.object(Path, "unlink", remove):
            install.uninstall()
        self.assertFalse(path.exists())

    def test_unsafe_name_refused_before_stopping_the_timer(self):
        with queue.locked() as (state, _):
            state["timer"] = dict(pid=123, started="then")
        (self.home / "config.json").write_text('{"name":"iPhone"}')
        with patch.object(queue, "started_at", return_value="then"), patch("os.killpg") as stop:
            with self.assertRaisesRegex(SystemExit, "name.*ios-slim"):
                install.uninstall()
            stop.assert_not_called()

    def test_folders_are_private(self):
        self.home.chmod(0o755)
        config.ensure_home()
        path = Path(config.scratch("first"))
        self.assertEqual([stat.S_IMODE(p.stat().st_mode) for p in (self.home, path.parent, path)], [0o700] * 3)
        with patch("os.getuid", return_value=os.getuid() + 1):
            with self.assertRaisesRegex(RuntimeError, "another user"):
                config.scratch("first")
            install.clean_scratch({"first"})
        self.assertTrue(path.is_dir())
        for make in (lambda p: p.symlink_to(self.project), lambda p: p.symlink_to("nowhere"), Path.touch):
            with patch.object(config, "SCRATCH", str(self.base / "planted")):
                make(Path(config.SCRATCH))
                with self.assertRaisesRegex(RuntimeError, "is a link, a file or"):
                    config.scratch("first")
                os.remove(config.SCRATCH)
