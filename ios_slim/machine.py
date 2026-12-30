#!/usr/bin/env python3
"""Measure the Mac for the queue and doctor, and guard each test run for runner.py.
Never stop a run on load average alone.

  machine.py                                 one reading, as JSON
  machine.py --check [--idle N] [--free N]   say how many more simulators can start now, or why none should: exit 1 if the
             [--lanes N]                     Mac is busy, 3 if it is in trouble, when not even one should
  machine.py --watch PID                     stop PID (SIGTERM) if the Mac gets into trouble; ends when PID does

Load has reached 54 with the CPU half idle: it counts hundreds of briefly runnable simulator threads.
Four hangs were a macOS bug instead. A process stuck in exec blocks kernel queries about it, including our sweep.
Services hang, then WindowServer stops and macOS panics 6 to 30 minutes later. Only a restart helps.
Warn in time to save work, and flush the recent readings first so they survive the crash.
"""
import argparse, collections, contextlib
import ctypes as C
import fcntl, json, mmap, os, re, select, signal, struct, subprocess, sys, time

FROZEN_S = 20      # a normal launch answers in milliseconds; a slow one (first run of a new binary) in a few seconds
LAG_MS = 2000      # WindowServer normally answers in 3-30 ms
MIN_FREE = 10      # percent of memory macOS calls free
EACH = 2 << 30     # memory of one simulator with its app, test runner and xcodebuild
CRITICAL = 4       # kern.memorystatus_vm_pressure_level: 1 normal, 2 warning, 4 critical
STRIKES = 3        # bad readings in a row before a run is stopped
HOME = os.path.abspath(os.environ.get("IOS_SLIM_HOME") or os.path.expanduser("~/.cache/ios-slim"))
HANGS = os.path.join(HOME, "hangs.jsonl")

libc = C.CDLL(None)


def sysctl_int(name, otherwise=None):
    value, size = C.c_int64(0), C.c_size_t(8)
    if not hasattr(libc, "sysctlbyname") or libc.sysctlbyname(name.encode(), C.byref(value), C.byref(size), None, 0):
        return otherwise
    return value.value


def cpu_ticks():
    """(busy, idle) ticks over all cores since boot."""
    info, count = (C.c_uint32 * 4)(), C.c_uint32(4)
    libc.host_statistics(libc.mach_host_self(), 3, info, C.byref(count))   # HOST_CPU_LOAD_INFO: user, system, idle, nice
    return info[0] + info[1] + info[3], info[2]


def swapped_out(before=0):
    with contextlib.suppress(OSError):   # macOS can't start vm_stat: memory is short, and the guard has to go on
        out = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
        page, count = re.search(r"page size of (\d+)", out), re.search(r"Swapouts:\s+(\d+)", out)
        return int(count[1]) * int(page[1]) if page and count else before
    return before


class Canary:
    """Runs `probe` in a child process each time it is asked, so a call that never returns blocks the child, not us."""

    def __init__(self, probe):
        self.at = mmap.mmap(-1, 24)   # the pid being asked about and its name, readable here when the child is stuck
        ask_r, self.ask = os.pipe()
        self.answer, answer_w = os.pipe()
        self.asked = None
        if os.fork() == 0:
            os.close(self.ask)
            os.close(self.answer)
            for stream in 1, 2:   # stuck, it would keep whoever reads our output waiting
                os.dup2(os.open(os.devnull, os.O_WRONLY), stream)
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            run = probe(self.at)
            try:
                while os.read(ask_r, 1):
                    run()
                    os.write(answer_w, b".")
            except OSError:   # it came unstuck after we had gone
                pass
            os._exit(0)
        os.close(ask_r)
        os.close(answer_w)

    def ping(self, wait):
        """Seconds the probe took, or how long it has been stuck so far (stuck=True)."""
        if self.asked is not None and select.select([self.answer], [], [], 0)[0]:
            os.read(self.answer, 1)   # the last one came late, after we stopped waiting; that was counted then
            self.asked = None
        if self.asked is None:
            self.asked = time.monotonic()
            os.write(self.ask, b".")
        ready, _, _ = select.select([self.answer], [], [], wait)
        took = time.monotonic() - self.asked
        if not ready:
            return took, True
        os.read(self.answer, 1)
        self.asked = None
        return took, False


def sweep_probe(at):
    proc = C.CDLL("/usr/lib/libproc.dylib")
    pids, info = (C.c_int * 16384)(), C.create_string_buffer(64)
    names = {}   # from the sweep before: a frozen process can't be asked

    def run():
        seen = {}
        for i in range(proc.proc_listallpids(pids, C.sizeof(pids))):
            at[:24] = struct.pack("q16s", pids[i], names.get(pids[i], b""))
            # PROC_PIDT_SHORTBSDINFO, which any user's process answers: four 32-bit numbers, then the name
            if proc.proc_pidinfo(pids[i], 13, C.c_uint64(0), info, 64) > 0:
                seen[pids[i]] = info.raw[16:32]
        names.clear()
        names.update(seen)
    return run


def window_probe(_):
    graphics = C.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    core = C.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    graphics.CGWindowListCopyWindowInfo.restype = C.c_void_p
    core.CFRelease.argtypes = [C.c_void_p]

    def run():
        windows = graphics.CGWindowListCopyWindowInfo(0, 0)
        if windows:
            core.CFRelease(windows)
    run()   # the first call loads things
    return run


class Meter:
    def __init__(self):
        self.sweep, self.windows = Canary(sweep_probe), Canary(window_probe)
        self.windows.ping(10)
        self.ticks, self.swap, self.when = cpu_ticks(), swapped_out(), time.monotonic()

    def read(self):
        """One reading; the rates cover the time since the last one."""
        ticks, swap, now = cpu_ticks(), swapped_out(self.swap), time.monotonic()
        # The tick counters are 32-bit and wrap.
        busy, idle = ((ticks[i] - self.ticks[i]) % 2**32 for i in (0, 1))
        swap_mb = (swap - self.swap) / 1e6 / max(now - self.when, 0.1)
        self.ticks, self.swap, self.when = ticks, swap, now
        lag, _ = self.windows.ping(LAG_MS / 1000 + 0.5)
        took, stuck = self.sweep.ping(2)
        return {
            "t": round(time.time(), 1),
            "cpu_idle": round(100 * idle / max(busy + idle, 1)),
            "mem_free": sysctl_int("kern.memorystatus_level"),
            "pressure": sysctl_int("kern.memorystatus_vm_pressure_level"),
            "swap_mb_s": round(swap_mb, 1),
            "lag_ms": round(lag * 1000),
            "frozen_s": round(took) if stuck else 0,
            "frozen_pid": struct.unpack("q", self.sweep.at[:8])[0] if stuck else 0,
            "frozen_name": self.sweep.at[8:24].split(b"\0")[0].decode(errors="replace") if stuck else "",
            "load1": round(os.getloadavg()[0], 1),
        }


def trouble(r):
    """What is dangerous about this reading, or None. Being busy is not: that only makes the run slower."""
    if r["pressure"] == CRITICAL:
        return "macOS reports critical memory pressure"
    if r["mem_free"] is not None and r["mem_free"] < MIN_FREE:
        return f"only {r['mem_free']}% of memory free (need {MIN_FREE}%)"
    if r["lag_ms"] >= LAG_MS:
        return f"the screen has stopped responding (WindowServer took {r['lag_ms'] / 1000:.0f} s to answer)"
    return None


def frozen(r):
    if r["frozen_s"] < FROZEN_S:
        return None
    return (f"process {r['frozen_pid']} ({r['frozen_name'] or 'new'}) has been frozen in the kernel for {r['frozen_s']} s. "
            "This is a macOS bug that ends in a crash: it cannot be undone. Tell the user now: "
            "save your work and restart the Mac within minutes. Don't restart it yourself")


def log_hang(what, readings):
    with contextlib.suppress(OSError), open(HANGS, "a") as out:   # the stop is worth more than its record
        out.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "what": what, "readings": list(readings)}) + "\n")
        out.flush()
        os.fsync(out.fileno())


def stopped():
    recent = collections.deque(maxlen=3)
    with contextlib.suppress(FileNotFoundError), open(HANGS) as log:
        for text in log:
            # A crash can leave the last line half written.
            with contextlib.suppress(ValueError, KeyError, TypeError, AttributeError):
                entry = json.loads(text)
                if entry["what"].startswith("stopped the test run:"):
                    recent.append(f"{entry['at']}  {entry['what']}")
    return recent


def line(r):
    return (f"CPU {r['cpu_idle']}% idle, memory {r['mem_free']}% free, swapping {r['swap_mb_s']} MB/s, "
            f"screen answers in {r['lag_ms']} ms (load average {r['load1']})")


def mine_to_stop():
    """Every run has a guard, and all see the same trouble. One run is stopped, and the others go on if that was enough."""
    path = os.path.join(os.path.dirname(HANGS), "stopped")
    with contextlib.suppress(OSError), open(path, "a+") as f:   # a full disk: rather all than none
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        if 0 <= time.time() - float(f.read() or 0) < 30:
            return False
        f.truncate(0)
        f.write(str(time.time()))
    return True


def ended(pid, seconds):
    """Waits that long at most. Asked of the kernel, because a process that nobody has collected yet still has its pid."""
    if pid not in ended.asked:
        ended.asked[pid] = select.kqueue()
        try:
            ended.asked[pid].control([select.kevent(pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD, select.KQ_NOTE_EXIT)], 0)
        except ProcessLookupError:
            return True
    return bool(ended.asked[pid].control(None, 1, seconds))


ended.asked = {}


def reading():
    """One, from a process of its own: it forks, and what a fork may do is little once the caller has threads."""
    out = subprocess.run([sys.executable, "-I", os.path.abspath(__file__)], stdout=subprocess.PIPE, text=True, check=True)
    return json.loads(out.stdout)


def read_once():
    meter = Meter()
    time.sleep(3)
    r = meter.read()
    while 0 < r["frozen_s"] < FROZEN_S:   # give a slow launch time to finish
        time.sleep(2)
        r = meter.read()
    return r


def no_room(r, idle, free):
    why = frozen(r) or trouble(r)
    if not why and r["cpu_idle"] < idle:
        why = f"CPU only {r['cpu_idle']}% idle (need {idle}%)"
    if not why and r["mem_free"] is not None and r["mem_free"] < free:
        why = f"only {r['mem_free']}% of memory free (need {free}%)"
    return why


def fits(r, idle, free, lanes):
    """How many more simulators, once there is room for one. Each further one needs its share of the idle CPU and EACH of memory."""
    more = [1 + (r["cpu_idle"] - idle) * lanes // 100]
    if r["mem_free"] is not None:
        more.append(1 + int((r["mem_free"] - free) / 100 * sysctl_int("hw.memsize", 8 << 30) // EACH))
    return max(1, min(more))


def main(arguments=None):
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true", help="say how many more simulators can start, or why none should")
    p.add_argument("--idle", type=int, default=8, help="percent of CPU idle needed to start")
    p.add_argument("--free", type=int, default=20, help="percent of memory free needed to start")
    p.add_argument("--lanes", type=int, default=1, help="how many simulators this Mac may have at most")
    p.add_argument("--watch", type=int, help=argparse.SUPPRESS)
    a = p.parse_args(arguments)
    if a.watch:
        meter = Meter()
        strikes, recent = 0, collections.deque(maxlen=60)
        while not ended(a.watch, 5) and os.getppid() == a.watch:
            r = meter.read()
            why, stuck = trouble(r), frozen(r)
            strikes = strikes + 1 if why else 0
            recent.append(r)
            if strikes >= STRIKES and not stuck and not mine_to_stop():
                strikes = 0
            if stuck or strikes >= STRIKES:
                log_hang(f"stopped the test run: {stuck or why}", recent)
                with contextlib.suppress(OSError):
                    print(f"stopped this run to protect the Mac: {stuck or why}. "
                          """Don't start it again until "ios-slim doctor" exits 0.""", flush=True)
                if stuck:
                    with contextlib.suppress(OSError):
                        subprocess.Popen(["osascript", "-e", 'display notification "Save your work and restart: macOS has '
                                          'a frozen process and may crash within minutes." with title "Restart this Mac"'])
                if not ended(a.watch, 0) and os.getppid() == a.watch:
                    os.kill(a.watch, signal.SIGTERM)
                os._exit(0)
        os._exit(0)

    r = read_once()
    if not a.check:
        print(json.dumps(r), flush=True)
        os._exit(0)
    why = no_room(r, a.idle, a.free)
    print(why or fits(r, a.idle, a.free, a.lanes), flush=True)
    if frozen(r) or trouble(r):
        os._exit(3)
    os._exit(1 if why else 0)


if __name__ == "__main__":
    main()
