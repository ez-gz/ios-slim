import json, os, signal, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch

from ios_slim import config, core, machine, queue

signal.signal(signal.SIGINT, signal.default_int_handler)  # an agent's shell may have ignored it
ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'bin' / 'ios-slim'
mac = unittest.skipUnless(sys.platform == 'darwin', 'requires proc_pidinfo or kqueue')


def until(predicate, timeout=5):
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
