import json, os, shutil, subprocess, sys
from pathlib import Path
from unittest.mock import patch

from ios_slim import build
from support import Command, Sandbox, mac, until


# Use Git directly when running under Xcode Python. The system launcher can start Xcode.
GIT = Path(sys.executable).with_name("git")
if not GIT.exists():
    GIT = Path("/usr/bin/git")


class TestBuild(Command):
    def test_multiple_plans_require_a_choice(self):
        self.ends(self.launch("plans"), 2, r'not run \(.*2 test plans \(Fast, Full\).*--plan NAME.*"plan".*\)')
        self.assertFalse((self.home / "calls").exists())

    def test_prepare_makes_the_project_of_a_new_checkout(self):
        settings = dict(scheme="Sample", prepare="/bin/mkdir Sample.xcodeproj", without=["speed"])
        (self.project / ".ios-slim.json").write_text(json.dumps(settings))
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

    def test_a_checkout_that_was_moved_does_not_test_the_one_in_its_old_place(self):
        (self.project / "A.swift").write_text("let price = 1")
        self.finish(self.launch("pass", "UI"))
        moved = self.base / "moved"
        self.project.rename(moved)
        shutil.copytree(moved, self.project)
        os.chdir(moved)
        self.work = moved / ".ios-slim"
        self.finish(self.launch("pass", "UI"))
        self.assertEqual((self.home / "builds").read_text().split(), ["built"] * 2)

    def test_prepare_runs_again_when_a_definition_changed_and_only_then(self):
        for name, text in (("app.yaml", "include: [../project/parts/base.yml]"),
                           ("parts/base.yml", "include:\n  - path: ../more.json"), ("more.json", "{}"), ("other.yml", "")):
            (self.project / name).parent.mkdir(exist_ok=True)
            (self.project / name).write_text(text)
        (self.project / "Sample.xcodeproj").mkdir()
        self.settings(prepare='echo ran >> "$HOME/prepared"; : xcodegen --spec app.yaml')
        for changed, runs in ((None, 1), ("other.yml", 1), ("app.yaml", 2), ("parts/base.yml", 3), ("more.json", 4)):
            if changed:
                with (self.project / changed).open("a") as f:
                    f.write(" ")
            self.ends(self.launch("pass", "--build"), 0, r"built \(.*\)")
            self.assertEqual(len((self.home / "prepared").read_text().split()), runs, changed)

    def test_a_failed_build_is_not_used_by_the_next_run(self):
        settings = self.project / ".ios-slim.json"
        good = json.loads(settings.read_text())
        self.finish(self.launch("pass", "UI"))
        settings.write_text(json.dumps(dict(good, build=["BROKEN=1"])))
        out = self.ends(self.launch("pass", "UI"), 1, r"failed \(build, \d+ s\)\. All of it: \.ios-slim/build\.log")
        self.assertIn("/Sample.swift:3: error: no such thing", out)
        self.assertIn("(in target 'Unit' from project 'Sample')\n", out)   # the end of a long line
        settings.write_text(json.dumps(good))
        self.finish(self.launch("pass", "UI"))
        self.assertEqual((self.home / "builds").read_text().split(), ["built"] * 3)

    def test_no_project(self):
        (self.project / ".ios-slim.json").write_text("{}")
        self.ends(self.launch("pass"), 2, r"not run \(no .*\)")

    def test_a_scheme_without_tests(self):
        words = (r'not run \(the scheme "Sample" has no tests to run; add a test target to its Test action, '
                 r'or name another scheme in \.ios-slim\.json: \{"scheme": "NAME"\}')
        self.ends(self.launch("no-tests"), 2, words + r"\)")   # xcodebuild doesn't say which there are
        self.tool("xcodebuild", """[ "$1" = -list ] || exec echo Fake;
            echo 'note: {"project": {"schemes": ["App", "Sample", "Kit"]}}' | /usr/bin/cut -c 7-""")
        self.ends(self.launch("no-tests"), 2, words + r"\. The others are App, Kit\)")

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

    def test_only_built(self):
        self.ends(self.launch("no-ui", "--build"), 0, r"built \(no test was run\)")
        self.assertFalse((self.home / "libraries").exists(), "nothing here loads them")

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

    def test_a_build_and_what_comes_before_it_say_that_they_go_on(self):
        self.settings(prepare="/bin/sleep .5")
        out = self.ends(self.launch("slow-build", "--build", QUIET=".2"), 0, r"built \(.*\)")
        self.assertRegex(out, r"\Aprepare: 0 s so far\n(prepare: .*\n)*"
                              r"building: \.ios-slim/build\.log has the output\nbuilding: 0 s so far\n")


class Parts(Sandbox):
    @mac
    def test_git_ignores_the_project_folder(self):
        self.tool("git", f'exec "{GIT}" "$@"')
        subprocess.run(["git", "init", "-q"], check=True)
        (self.project / ".gitignore").write_text("ios/\n")
        (self.project / "Shared.swift").touch()
        root = self.project / "ios"
        (root / "App").mkdir(parents=True)
        source = root / "App/A.swift"
        source.touch()
        names = build.files(root, [])
        self.assertIn("../Shared.swift", names)
        before = build.fingerprint(root, names)
        source.write_text("struct A {}")
        self.assertNotEqual(before, build.fingerprint(root, build.files(root, [])))

    @mac
    def test_the_whole_repository_is_looked_at(self):
        self.tool("git", f'exec "{GIT}" "$@"')
        subprocess.run(["git", "init", "-q"], check=True)
        for name in ("apps/ios/App.swift", "apps/ios/.ios-slim/built.json", "apps/mac/.ios-slim.json", "apps/mac/.ios-slim/a",
                     "packages/größe/K.swift", "packages/Read.md", "docs/a.txt", "apps/ios/docs/a.txt"):
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        (self.project / ".ios-slim.json").unlink()
        found = lambda *ignore: build.files(str(self.project / "apps/ios"), ignore)
        self.assertEqual(found("*.md"), ["../../docs/a.txt", "../../packages/größe/K.swift", "App.swift", "docs/a.txt"])
        self.assertEqual(found("*.md", "docs/*", "../../docs/*"), ["../../packages/größe/K.swift", "App.swift"])

    def test_another_file_with_the_old_ones_size_and_time_is_a_change(self):
        source = self.project / "A.swift"
        source.write_text("let price = 1")
        before, was = build.fingerprint(self.project, ["A.swift"]), source.stat()
        source.write_text("let price = 2")
        os.utime(source, ns=(was.st_atime_ns, was.st_mtime_ns))
        self.assertNotEqual(before, build.fingerprint(self.project, ["A.swift"]))

    def test_what_makes_a_project(self):
        made = ["project.yml", "project.yaml", "Podfile.lock", "Kit.podspec",
                "Plugin.swift", "Package.swift", "Workspace.swift", "Tuist.swift", "Tuist/Package.swift"]
        for folder in ("", "ios/", "../../apps/ios/"):
            self.assertTrue(all(build.PROJECT_INPUTS.fullmatch(folder + name) for name in made))
        self.assertFalse(any(map(build.PROJECT_INPUTS.fullmatch, ("App/MyProject.swift", "MyTuist/a", "Podfile.md"))))

    @mac
    def test_a_library_build_that_fails_without_an_error_line(self):
        self.tool("build.sh", "echo 'mkdir: /x: Operation not permitted'; exit 1")
        said = []
        with patch.object(build, "INJECT", str(self.bin)), patch.object(build, "xcode_version", lambda: "Xcode 16"):
            self.assertIsNone(build.libraries(said.append))
        self.assertIn("Operation not permitted", said[0])
