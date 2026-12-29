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
    def rebuild_after_edit(self, path, **env):
        builds = self.home / "builds"
        builds.unlink(missing_ok=True)
        for text, count in (("first", 1), (None, 1), ("second", 2)):
            if text:
                path.write_text(text)
            self.ends(self.launch("pass", "--build", **env), 0, r"built \(.*\)")
            self.assertEqual(builds.read_text().split(), ["built"] * count)

    def test_ignored_files_that_are_built(self):
        self.tool("git", f'exec "{GIT}" "$@"')
        subprocess.run(["git", "init", "-q"], check=True)
        (self.project / ".gitignore").write_text("Local/\n")
        (self.project / "Local").mkdir()
        for name in ("Generated.swift", "Secrets.xcconfig"):
            with self.subTest(name=name):
                self.rebuild_after_edit(self.project / "Local" / name)

    def test_a_nested_checkout_is_not_built(self):
        self.tool("git", f'exec "{GIT}" "$@"')
        subprocess.run(["git", "init", "-q"], check=True)
        (self.project / ".gitignore").write_text("ignored/\n")
        for name in ("ignored/worktree", "worktree"):
            with self.subTest(name=name):
                (self.project / name).mkdir(parents=True)
                subprocess.run(["git", "init", "-q", name], check=True)
                self.ends(self.launch("pass", "--build"), 0, r"built \(.*\)")
                (self.project / name / "Other.swift").write_text("theirs")
                before = (self.home / "builds").read_text()
                self.ends(self.launch("pass", "--build"), 0, r"built \(.*\)")
                self.assertEqual((self.home / "builds").read_text(), before)

    def test_sources_below_a_directory_link(self):
        self.tool("git", f'exec "{GIT}" "$@"')
        subprocess.run(["git", "init", "-q"], check=True)
        shared = self.base / "Shared Kit"
        shared.mkdir()
        (self.project / "Kit").symlink_to(shared)
        self.rebuild_after_edit(shared / "Größe.swift")

    def test_sources_inside_a_submodule(self):
        self.tool("git", f'exec "{GIT}" "$@"')
        subprocess.run(["git", "init", "-q"], check=True)
        kit = self.project / "Kit"
        subprocess.run(["git", "init", "-q", "Kit"], check=True)
        subprocess.run(["git", "update-index", "--add", "--cacheinfo", "160000," + "1" * 40 + ",Kit"], check=True)
        self.rebuild_after_edit(kit / "Price.swift")

    def test_a_local_package_outside_the_checkout(self):
        project = self.project / "Sample.xcodeproj"
        project.mkdir()
        (project / "project.pbxproj").write_text('{ isa = XCLocalSwiftPackageReference; relativePath = "../Shared Kit"; }')
        kit = self.base / "Shared Kit"
        (kit / "Sources").mkdir(parents=True)
        (kit / "Package.swift").touch()
        self.rebuild_after_edit(kit / "Sources/Price.swift")

    def test_an_external_build_settings_file(self):
        self.settings(build=["-xcconfig", "../Local Settings.xcconfig"])
        self.rebuild_after_edit(self.base / "Local Settings.xcconfig")

    def test_an_environment_build_settings_file(self):
        path = self.base / "Override.xcconfig"
        self.rebuild_after_edit(path, XCODE_XCCONFIG_FILE=str(path))

    def test_without_git_in_a_path_with_spaces(self):
        (self.bin / "git").unlink()
        self.project = self.project.rename(self.base / "My App")
        self.work = self.project / ".ios-slim"
        self.settings(compileCache=True)
        for text in ("first", "second"):
            (self.project / "App.swift").write_text(text)
            result, out = self.finish(self.launch("no-ui", "Unit"))
            self.assertEqual(list(result["tests"]), ["Unit/Child/testBase", "Unit/Sibling/testBase"])
            self.assertIn("compileCache is off", out)
        self.assertEqual((self.home / "builds").read_text().split(), ["built"] * 2)

    def test_an_ignored_workspace_can_change_the_build(self):
        self.tool("git", f'exec "{GIT}" "$@"')
        subprocess.run(["git", "init", "-q"], check=True)
        (self.project / ".gitignore").write_text("*.xcworkspace\n")
        path = self.project / "App.xcworkspace"
        path.mkdir()
        self.settings(project=None)
        for text in ("App", "App and Pods"):
            (path / "contents.xcworkspacedata").write_text(text)
            self.ends(self.launch("pass", "--build"), 0, r"built \(.*\)")
        self.assertEqual((self.home / "builds").read_text().split(), ["built"] * 2)

    def test_what_git_ignores_beside_an_ignored_workspace(self):
        space = self.base / "App.xcworkspace"
        user = space / "xcuserdata/me.xcuserdatad"
        project = self.base / "Made/App.xcodeproj"
        for folder in (user / "xcschemes", project):
            folder.mkdir(parents=True)
        (space / "contents.xcworkspacedata").write_text(
            '<Workspace><Group location="group:Made"><FileRef location="group:App.xcodeproj"/></Group></Workspace>')
        for path in (project / "project.pbxproj", user / "xcschemes/App.xcscheme", user / "UserInterfaceState.xcuserstate"):
            path.touch()
        self.assertEqual({os.path.basename(path) for path in build.project_files(str(space))},
                         {"contents.xcworkspacedata", "project.pbxproj", "App.xcscheme"})

    def test_another_xcode_even_of_the_same_version(self):
        self.tool("xcode-select", 'echo "$SELECTED"')
        for selected, override in (("First", ""), ("Other", ""), ("Other", "Override"), ("Other", "Override")):
            self.ends(self.launch("pass", "--build", SELECTED=selected, DEVELOPER_DIR=override), 0, r"built \(.*\)")
        self.assertEqual((self.home / "builds").read_text().split(), ["built"] * 3)

    def test_an_invalid_developer_directory_stops_before_building(self):
        self.tool("xcodebuild", "echo 'invalid developer directory' >&2; exit 1")
        self.ends(self.launch("pass", "--build"), 2, r"not run \(.*DEVELOPER_DIR.*xcode-select.*invalid developer directory.*\)")
        self.assertFalse((self.home / "builds").exists())

    def test_missing_xcode_tools(self):
        (self.bin / "xcodebuild").unlink()
        self.ends(self.launch("pass"), 2, r"not run \(.*xcodebuild.*PATH.*ios-slim doctor.*\)")

    def test_listing_a_workspace_uses_only_validation_flags_the_project_set(self):
        self.settings(project=None, workspace="My App.xcworkspace", scheme=None,
                      build=["-skipMacroValidation", "-skipPackagePluginValidation", "CODE_SIGNING_ALLOWED=NO"])
        self.tool("xcodebuild", """[ "$1" = -list ] || exec /bin/echo Fake
            printf '%s\\n' "$@" > "$HOME/list"
            echo '{"workspace":{"schemes":["My Größe","Pods-App","Lib-Package"]}}'""")
        _, out = self.finish(self.launch("pass", "UI"))
        self.assertIn("scheme My Größe", out)
        self.assertEqual((self.home / "list").read_text().splitlines(),
                         ["-list", "-json", "-workspace", "My App.xcworkspace", "-skipMacroValidation", "-skipPackagePluginValidation"])

    def test_list_errors_do_not_lose_the_reason_or_the_next_step(self):
        self.settings(scheme=None)
        self.tool("xcodebuild", "echo 'error: Macro must be enabled'; exit 1")
        self.ends(self.launch("pass"), 2, r'not run \(.*-list.*"scheme".*Macro must be enabled.*\)')
        self.tool("xcodebuild", """echo '{"project":{"name":"App"}}'""")
        self.ends(self.launch("pass"), 2, r"not run \(no schemes.*Share a scheme.*\)")

    def test_multiple_plans_require_a_choice(self):
        self.ends(self.launch("plans"), 2, r'not run \(.*2 test plans \(Fast, Full\).*--plan NAME.*"plan".*\)')
        self.assertFalse((self.home / "calls").exists())

    def test_plans_are_named_and_chosen_by_their_metadata(self):
        self.ends(self.launch("named-plans"), 2, r"not run \(.*2 test plans \(Daily Tests, Full\).*--plan NAME.*\)")
        self.finish(self.launch("named-plans", "--plan", "Daily Tests", "UI"))
        self.assertIn("Daily_Tests_", json.loads((self.work / "built.json").read_text())["xctestrun"])

    def test_build_errors_say_what_to_do_without_changing_the_build(self):
        for reason, hint in (("Scheme App is not currently configured", "Share"),
                             ("Macro must be enabled", "trust"),
                             ("Package plugin must be enabled", "trust"),
                             ("Code signing failed", "Signing"),
                             ("Could not resolve host: server", "network")):
            with self.subTest(reason=reason):
                out = self.ends(self.launch("pass", BUILD_ERROR=reason), 1, r"failed \(build, .*\).*")
                self.assertIn(reason, out)
                self.assertIn(hint, out)

    def test_a_build_script_can_say_why_it_failed_before_xcode_says_that_it_did(self):
        reason = "curl: (6) Could not resolve host: server\nerror: Command PhaseScriptExecution failed with a nonzero exit code"
        out = self.ends(self.launch("pass", BUILD_ERROR=reason), 1, r"failed \(build, .*\).*")
        self.assertIn("Could not resolve host", out)
        self.assertIn("network", out)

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

    def test_changing_folders_cannot_escape_a_parent_settings_file(self):
        self.settings(project=None)
        folder = self.project / "apps/ios"
        (folder / "App.xcodeproj").mkdir(parents=True)
        os.chdir(folder)
        self.ends(self.launch("pass"), 2, r'not run \(no .*apps/ios.*"project".*"workspace".*\.ios-slim\.json.*\)')

    def test_build_arguments_cannot_make_the_tests_repeat(self):
        for arg in ("-run-tests-until-failure", "-retry-tests-on-failure", "-test-iterations"):
            self.settings(build=[arg])
            self.ends(self.launch("pass", "UI"), 2, rf'not run \(.*{arg}.*"build".*--repeat.*xcodebuild test.*\)')
        self.assertFalse((self.home / "builds").exists())

    def test_a_scheme_without_tests(self):
        words = (r'not run \(the scheme "Sample" has no tests to run; add a test target to its Test action, '
                 r'or name another scheme in \.ios-slim\.json: \{"scheme": "NAME"\}')
        self.ends(self.launch("no-tests"), 2, words + r"\)")   # xcodebuild doesn't say which there are
        self.tool("xcodebuild", """[ "$1" = -list ] || exec /bin/echo Fake;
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
