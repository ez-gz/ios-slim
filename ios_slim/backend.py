"""Run the project's lane.up, request and lane.down commands for runner.py.
Never tear down a backend that another run has started using."""
import contextlib, os, subprocess, tempfile, time, uuid

from . import child, config

SETUP = 600   # seconds that `lane.up` may take
DOWN = 60     # seconds that a run waits for a `lane.down` that has begun
LATE = 10     # seconds that requests may go on after the tests, all together: the simulator isn't given back before that


def up(root, folder, lane, env):
    """Runs the project's `lane.up`. What it writes to $IOS_SLIM_ENV goes to the app and the tests."""
    path = f"{folder}/lane-{env['IOS_SLIM_LANE']}.env"
    open(path, "w").close()
    if lane.get("down"):
        use(root, env["IOS_SLIM_LANE"])
    with open(path + ".log", "w+", errors="replace") as log:
        try:
            code = child.shell(lane["up"], timeout=SETUP, cwd=root, env={**os.environ, **env, "IOS_SLIM_ENV": path}, stdout=log, stderr=log)
            why = f"exit code {code}"
        except RuntimeError as error:   # out of time
            code, why = 1, error
        if code:
            log.seek(0)
            raise RuntimeError(f"lane.up failed ({why}): {log.read().strip()[-300:]}\nAll of it: {os.path.relpath(log.name)}")
    with open(path) as f:
        return dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)


def forget(udid):
    """Removes the request of a run that was stopped. Before the tests start: `answer` can come later than their first request."""
    with contextlib.suppress(FileNotFoundError):
        os.remove(config.scratch(udid) + "/host.request")


def answer(root, command, udid, env, ended, problems):
    """Answer SlimHost requests. The lane appends its finish time to `ended`, starting the timeout for all remaining requests."""
    folder = config.scratch(udid)
    asked, answered = folder + "/host.request", folder + "/host.ack"
    over = False
    while not over or os.path.exists(asked):   # one more look after the end: what was asked until then is answered too
        over = bool(ended)
        if not os.path.exists(asked):
            time.sleep(0.05)
            continue
        with open(asked) as f:
            nonce, _, words = f.read().partition("\n")
        os.remove(asked)
        with tempfile.TemporaryFile("w+") as errors:
            try:
                args = ["/bin/bash", "-c", command + ' "$@"', "request", *words.split("\n")]
                code, out = child.run(args, cwd=root, timeout=LATE, after=ended,
                                      env={**os.environ, **env}, stdout=subprocess.PIPE, stderr=errors, text=True)
            except RuntimeError:
                problems.append(f"request {' '.join(words.split())} was still going {LATE} s after the tests, and was ended. "
                                "Let the test wait for it (slimHost's `timeout`)")
                return
            errors.seek(0)
            if code:
                problems.append(f"request {' '.join(words.split())} failed: {(errors.read() or out).strip()[-200:]}")
        with open(answered + ".new", "w") as f:
            f.write(f"{nonce}\n{'failed' if code else 'ok'}\n{out}")
        os.replace(answered + ".new", answered)


def use(root, n):
    """Marks a use: a file, and what it says now. It is there until `lane.down` runs (`ios-slim uninstall` asks)."""
    path, words = f"{config.HOME}/lane-{n}-{config.project_key(root)}.used", f"{uuid.uuid4().hex} {root}"
    until = time.monotonic() + DOWN
    while os.path.exists(path + ".down") and time.monotonic() < until:   # it would stop what `lane.up` is about to start
        time.sleep(0.1)
    with open(path, "w") as f:
        f.write(words)
    return path, words


def down_when_idle(root, n, udid, lane):
    """Leaves a `sleep` that runs `lane.down` afterwards, unless the lane is used again before that."""
    subprocess.Popen(["/bin/sh", "-c", 'sleep "$1"; [ "$(cat "$2")" != "$3" ] || { mv "$2" "$2.down"; /bin/bash -c "$4"; rm "$2.down"; }',
                      "ios-slim",
                      str(lane.get("idle", 1800)), *use(root, n), lane["down"]],
                     cwd=root, env={**os.environ, "IOS_SLIM_LANE": n, "SIM_UDID": udid},
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
