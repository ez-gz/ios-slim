import errno, json, os
from unittest.mock import patch

from ios_slim import config
from support import Sandbox


class Settings(Sandbox):
    def test_a_read_only_home_is_not_always_a_sandbox(self):
        for error in (PermissionError(errno.EACCES, "denied", str(self.home)),
                      OSError(errno.EROFS, "read-only file system", str(self.home))):
            self.assertIn("writable home", config.explain(error))

    def test_empty_home_does_not_try_to_create_a_cache_at_the_root(self):
        with patch.dict(os.environ, HOME="", IOS_SLIM_HOME=""), self.assertRaisesRegex(RuntimeError, "HOME"):
            config.ensure_home()

    def test_settings_further_up_count_only_if_they_are_the_users(self):
        (self.project / config.FILE).write_text('{"prepare": "true"}')
        below = self.project / "below"
        below.mkdir()
        (below / ".git").mkdir()   # where the search ends
        (below / "deeper").mkdir()
        (below / config.FILE).write_text('{"scheme": "Up"}')
        os.chdir(below / "deeper")
        self.assertEqual((config.project()[0], config.project()[1]["scheme"]), (str(below), "Up"))
        with patch.object(config, "ensure_home"), patch("os.getuid", return_value=os.getuid() + 1):
            self.assertEqual(config.project(), (str(below / "deeper"), config.PROJECT))
            os.chdir(below)
            self.assertEqual(config.project()[1]["scheme"], "Up")

    def test_bad_mac_setting_names_the_problem(self):
        for key, value in [("lanes", True), ("free", -1), ("devices", [1]), ("maxLanes", 2)]:
            with self.subTest(key=key):
                (self.home / "config.json").write_text(json.dumps({key: value}))
                with self.assertRaisesRegex(SystemExit, f"ios-slim: .*\\b{key}\\b"):
                    config.mac()

    def test_bad_project_setting_names_the_problem(self):
        for key, value in [("scheme", 1), ("stall", "5"), ("compileCache", 1), ("build", "-quiet"),
                           ("animations", "yes"), ("share", "test"), ("lane", {"start": "true"}), ("lane", {"up": 1}),
                           ("lane", {"idle": -1}), ("lane", {"idle": "60"}), ("schemes", [])]:
            with self.subTest(key=key):
                (self.project / config.FILE).write_text(json.dumps({key: value}))
                with self.assertRaisesRegex(SystemExit, f"ios-slim: .*\\b{key}\\b"):
                    config.project()
