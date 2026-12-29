#!/usr/bin/env python3
"""child.py PID COMMAND...: runs COMMAND, and stops it with all it started when process PID goes, even by `kill -9`.
Without it a killed run leaves its xcodebuild working on a simulator the queue has already lent to somebody else."""
import contextlib, os, select, signal, subprocess, sys, time


def start(command, **kw):
    """The command as a child of this process that doesn't outlive it."""
    return subprocess.Popen([sys.executable, os.path.abspath(__file__), str(os.getpid()), *command], **kw)


def run(command, timeout=None, after=None, **kw):
    """Return (exit code, output). With `after`, the timeout starts when the caller appends a timestamp.
    Terminate the whole group on timeout: subprocess.run would kill only child.py."""
    child = start(command, **kw)
    try:
        while after is not None and not after:
            with contextlib.suppress(subprocess.TimeoutExpired):
                out, _ = child.communicate(timeout=1)
                return child.returncode, out
        remaining = after[0] + timeout - time.monotonic() if after else timeout
        out, _ = child.communicate(timeout=remaining)
        return child.returncode, out
    except BaseException as error:
        child.terminate()
        child.wait()
        if isinstance(error, subprocess.TimeoutExpired):
            raise RuntimeError(f"it took longer than {timeout} s") from None
        raise


def shell(command, **kw):
    """Its exit code."""
    return run(["/bin/bash", "-c", command], **kw)[0]


def main():
    parent = int(sys.argv[1])
    events = select.kqueue()
    child, early = None, []

    def stop(*_):
        """The command and all it started. In 3 s at most: the queue lends the simulator again after 5 (queue.GRACE)."""
        for how, seconds in ((signal.SIGTERM, 2.5), (signal.SIGKILL, 0.5)):
            until = time.monotonic() + seconds
            try:
                os.killpg(child.pid, how)
                while time.monotonic() < until:
                    child.poll()
                    os.killpg(child.pid, 0)
                    time.sleep(0.05)
            except (ProcessLookupError, PermissionError):   # nobody is left (macOS says "not permitted" of a group of zombies)
                return

    def leave(number, *_):
        if not child:   # it is just being started: below, once it can be stopped
            return early.append(number)
        for again in (signal.SIGTERM, signal.SIGINT):   # it would start the 3 s over
            signal.signal(again, signal.SIG_IGN)
        stop()
        sys.exit(128 + number)
    signal.signal(signal.SIGTERM, leave)
    signal.signal(signal.SIGINT, leave)
    child = subprocess.Popen(sys.argv[2:], start_new_session=True)
    if early:
        leave(*early)
    for pid in (parent, child.pid):
        try:
            events.control([select.kevent(pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD, select.KQ_NOTE_EXIT)], 0)
        except ProcessLookupError:
            if pid == parent:
                stop(); sys.exit(1)
    while child.poll() is None:
        if any(e.ident == parent for e in events.control(None, 1, 5)):
            stop(); sys.exit(1)
    if child.returncode < 0:   # what it had started goes on, on a simulator that the queue is about to lend again
        stop()
    sys.exit(child.returncode if child.returncode >= 0 else 128 - child.returncode)


if __name__ == "__main__":
    main()
