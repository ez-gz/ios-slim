import json, os, signal, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch

from ios_slim import config, core, machine, queue

signal.signal(signal.SIGINT, signal.default_int_handler)  # an agent's shell may have ignored it
ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'bin' / 'ios-slim'
mac = unittest.skipUnless(sys.platform == 'darwin', 'requires proc_pidinfo or kqueue')


def until(predicate, timeout=30):
    end = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= end:
            raise AssertionError(f'timed out waiting for {predicate}')
        time.sleep(.01)


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.home, self.project, self.bin = (self.base / n for n in ('home', 'project', 'bin'))
        for d in (self.home, self.project, self.bin):
            d.mkdir()
        home = str(self.home)
        env = dict(HOME=home, IOS_SLIM_HOME=home, PATH=str(self.bin), TMPDIR=str(self.base),
                   IOS_SLIM_SESSION='one', IOS_SLIM_MEMORY='60', PYTHONDONTWRITEBYTECODE='1')
        for p in (patch.dict(os.environ, env, clear=True), patch.object(config, 'HOME', home),
                  patch.object(config, 'SCRATCH', str(self.base / 'scratch')),
                  patch.multiple(queue, HOME=home, STATE=home + '/state.json'),
                  patch.object(machine, 'HANGS', home + '/hangs.jsonl')):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project)
        self.devices('first', 'second')
        state = core.new_state()
        state['room'] = dict(ok=True, at=time.time() + 3600)  # don't run the Mac probes
        Path(queue.STATE).write_text(json.dumps(state))
        (self.project / '.ios-slim.json').write_text('{}')

    def devices(self, *names):
        (self.home / 'config.json').write_text(json.dumps(dict(devices=names, off=0)))

    def tool(self, name, script):
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + script + '\n')
        path.chmod(0o755)

    def start(self, *args, **env):
        p = subprocess.Popen([sys.executable, *args], env={**os.environ, **env},
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        def cleanup():
            if p.poll() is None:
                p.kill()
            p.wait(timeout=3)
            p.stdout.close()
        self.addCleanup(cleanup)
        return p


@mac
class Command(Sandbox):
    THREE = (r"not run \(three simulators did not come up: fix what the lines above say\. "
             r"""If it isn't lane\.up, run "ios-slim doctor", and don't start again until it exits 0\.\)""")

    def setUp(self):
        super().setUp()
        self.work = self.project / ".ios-slim"
        self.settings(project="Sample.xcodeproj", scheme="Sample", without=["speed"], timeout=6)
        (self.bin / "machine.py").write_text("raise SystemExit(1)\n")   # 0 says that it stopped the run
        self.tool("git", "exit 1")
        self.tool("caffeinate", "exit 0")
        self.tool("xcrun", """echo '{"devices":{}}'""")
        self.tool("xcodebuild", '[ "$1" = -version ] || exit 2; echo Fake')

    def settings(self, **more):
        path = self.project / ".ios-slim.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), **more}))

    def launch(self, scenario, *args, lanes=1, **env):
        return self.start(ROOT / "tests" / "fake_xcodebuild.py", "test", "--lanes", str(lanes), *args,
                          SCENARIO=scenario, PYTHONPATH=str(ROOT), **env)

    def ends(self, p, code, line):
        """The exit code and the whole last line, a regular expression. All it said."""
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, code, out)
        self.assertRegex(out.splitlines()[-1], f"^RESULT: {line}$")
        self.assertEqual(out.count("RESULT: "), 1, out)
        return out

    def finish(self, p, code=0):
        out = self.ends(p, code, "failed" if code else "passed")
        folder, = (self.work / "runs").glob(f"*-{p.pid}")
        result = json.loads((folder / "result.json").read_text())
        self.assertEqual(result["ok"], code == 0, out)
        return result, out

    def failures(self):
        return (self.work / "failed").read_text().split()

    def calls(self):
        return [json.loads(line) for line in (self.home / "calls").read_text().splitlines()]
