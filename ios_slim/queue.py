"""Share this Mac's simulators and named turns under a file lock, without a server.
Never lend a dead caller's simulator until child.py has had time to stop its commands (GRACE).
core.py decides who goes next; machine.py says whether another simulator fits.
"""
import contextlib, ctypes, fcntl, json, os, re, shutil, subprocess, sys, time

from . import child, config, core, machine

HOME = config.HOME
STATE = HOME + "/state.json"
TIGHT = 15         # below this much free memory only one may be busy
ROOM_FOR = 6.0      # seconds a reading of the Mac is good for
PLAN_FOR = 60.0     # and one that had room for several, until they are open: while they boot, a new one would only see a busy Mac
GRACE = 5.0         # after a job's process dies, its xcodebuild is stopped (child.py): at most 3 s
PATIENCE = 120      # seconds after which a Mac that is only busy gets its first simulator all the same
SERVICES = "/private/var/tmp/com.apple.CoreSimulator.SimDevice."   # and a simulator's id: the folder that says what is off in it (slim.py)
libc = ctypes.CDLL(None)


class Refused(RuntimeError):
    pass


def memory_free():
    """Percent of memory macOS calls free: 30 microseconds to ask, so every command does."""
    if "IOS_SLIM_MEMORY" in os.environ:
        return int(os.environ["IOS_SLIM_MEMORY"])
    return machine.sysctl_int("kern.memorystatus_level", 100)


def started_at(pid):
    """Detect reused pids. Ask the kernel directly: `ps` for every waiting pair cost 40 processes a second."""
    info = (ctypes.c_uint32 * 34)()   # proc_bsdinfo: state at [1] (5: zombie), start in seconds at byte 120, microseconds at 128
    if libc.proc_pidinfo(int(pid), 3, ctypes.c_uint64(0), info, 136) < 136:
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            return None
        except PermissionError:
            pass
        return "unknown"   # it is there, and the kernel didn't say more: never a reason to give its simulator away
    if info[1] == 5:
        return None
    return "{}.{:06}".format(*(ctypes.c_uint64.from_buffer(info, at).value for at in (120, 128)))


def cap(c):
    """(how many simulators may be busy just now, why not all of them)"""
    free = memory_free()
    if free < TIGHT:
        return 1, f"memory is short ({free}% free)"
    return c["lanes"], ""


@contextlib.contextmanager
def locked(uninstall=False):
    config.ensure_home()
    with open(HOME + "/lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not os.path.exists(lock.name) or not os.path.samefile(lock.fileno(), lock.name):
            raise Refused("ios-slim was uninstalled while waiting for the queue")
        before = None
        try:
            with open(STATE) as f:
                before = f.read()
            state = json.loads(before)
        except FileNotFoundError:
            state = core.new_state()
        except ValueError:   # never written half (see below), so somebody edited it: keep theirs, start again
            os.replace(STATE, STATE + ".broken")
            state = core.new_state()
        now = time.time()
        # After the clock was set back a dead job, or the last reading of the Mac, would stay until it had caught up.
        for one in (state, state.get("room") or {}, *state["jobs"].values(), *state["lanes"].values(), *state["usage"].values()):
            one.update({key: now for key in ("at", "joined", "died", "since", "ended") if one.get(key, 0) > now})
        for job in list(state["jobs"].values()):
            begun = started_at(job["pid"])
            if begun and job["pid_started"] == "unknown":
                job["pid_started"] = begun
            if begun not in (job["pid_started"], "unknown"):
                job["closed"] = True
                if not core.lanes_of(state, job["id"]) or now - job.setdefault("died", now) > GRACE:
                    finish(state, now, job["id"])
        yield state, now
        if uninstall:
            os.unlink(lock.name)
            return
        room, c = state.get("room") or {}, config.mac()
        late = not core.busy(state) and any(now - max(j["joined"], state.get("ended", 0)) > PATIENCE for j in state["jobs"].values())
        fresh = still_good(room, now)
        fits = int(fresh and room["ok"])
        if fresh and not fits:
            fits = int(late and room.get("healthy", False))
        granted = core.schedule(state, now, fits, [str(n + 1) for n in range(c["lanes"])], cap(c)[0])
        if fresh:   # each reading is spent once
            room["ok"] = max(0, fits - sum(state["lanes"][n]["opening"] for _, n in granted))
        tell_yields(state)
        after = json.dumps(state, indent=1)
        if after != before:
            with open(STATE + ".new", "w") as f:
                f.write(after)
            os.replace(STATE + ".new", STATE)


def finish(state, now, job_id):
    if job_id in state["jobs"]:
        for n in core.lanes_of(state, job_id):
            hand_back(state, now, n)
        core.leave(state, now, job_id)


def hand_back(state, now, n, broken=False):
    """Retire this lane's yield request. A runner may have answered another lane's request instead."""
    lanes = state["lanes"]
    job = state["jobs"].get((lanes.get(n) or {}).get("job")) or {}
    if job.get("yield_dir"):
        asked = [m for m in core.lanes_of(state, job["id"]) if lanes[m]["yielding"]]
        read = [m for m in asked if lanes[m].get("said") and not os.path.exists(f"{job['yield_dir']}/yield-{m}")]
        answered_another = read and n not in read
        if answered_another and not broken and not lanes[n]["opening"]:
            if n in asked:
                with contextlib.suppress(OSError):   # some runner has just read that one too
                    os.rename(f"{job['yield_dir']}/yield-{n}", f"{job['yield_dir']}/yield-{read[0]}")
            else:
                lanes[n]["yielding"], lanes[read[0]]["yielding"], lanes[read[0]]["said"] = True, False, False
        with contextlib.suppress(OSError):
            os.remove(f"{job['yield_dir']}/yield-{n}")
    core.give_back(state, now, n, broken)
    state["ended"] = now   # not when somebody stops waiting: that would put off the first simulator of the others


def tell_yields(state):
    """A runner removes the yield file it answers. Rewriting it during shutdown would send a second runner home."""
    for n, lane in state["lanes"].items():
        folder = state["jobs"][lane["job"]].get("yield_dir") if lane["job"] else None
        if folder and os.path.isdir(folder):
            path = f"{folder}/yield-{n}"
            if lane["yielding"]:
                if not lane.get("said"):
                    open(path, "a").close()
            else:
                with contextlib.suppress(FileNotFoundError):
                    os.remove(path)
        lane["said"] = lane["yielding"]


def still_good(room, now, spare=0):
    return now - room.get("at", 0) < (max(PLAN_FOR, ROOM_FOR) if room.get("ok") else ROOM_FOR) - spare


def cannot_open(state, c):
    if core.opening(state) >= core.AT_ONCE:
        return "others are starting"
    if len(state["lanes"]) >= c["lanes"]:
        return f"all {c['lanes']} are on"
    limit, why = cap(c)
    if core.busy(state) >= limit:
        return why


def no_more(state, c):
    """The end of a sentence that says why no other simulator opens just now. Empty if all are on or nothing is known."""
    if len(state["lanes"]) >= c["lanes"]:
        return ""
    why = cannot_open(state, c) or (state.get("room") or {}).get("why")
    return f"; no more for now: {why}" if why else ""


def must_look(state, now):
    """Whether a new simulator is what's missing and nobody has just read the Mac. Then the caller does."""
    room = state.get("room") or {}
    if cannot_open(state, config.mac()) or still_good(room, now, 1):
        return False
    state["room"] = {"ok": 0, "why": room.get("why") or "reading the Mac", "at": now}
    return True


def look_for_room():
    """Reads the Mac: ~4 s, so not while holding the lock. Those that are starting hardly show in it yet: they are taken off."""
    c = config.mac()
    out = subprocess.run([sys.executable, "-I", os.path.dirname(os.path.abspath(__file__)) + "/machine.py", "--check",
                          "--idle", str(c["idle"]), "--free", str(c["free"]), "--lanes", str(c["lanes"])], capture_output=True, text=True)
    why, more = ("", int(out.stdout)) if not out.returncode else (out.stdout.strip(), 0)
    if out.returncode and not why:
        why = f"machine.py, which reads the Mac, crashed: {(out.stderr.strip().splitlines() or [out.returncode])[-1]}"
    with locked() as (state, now):
        starting = core.opening(state)
        if more and more <= starting:
            why = "another simulator is starting"
        state["room"] = {"ok": max(0, more - starting), "healthy": out.returncode != 3, "why": why, "at": now}


def kind_of_simulator(listed, device):
    """(the device's name, the newest iOS runtime that has it or None), from what `simctl list -j` says."""
    def device_names(runtime):
        return [d["name"] for d in runtime.get("supportedDeviceTypes", [])]
    runtimes = sorted((r for r in listed.get("runtimes", []) if r["isAvailable"] and ".iOS-" in r["identifier"]),
                      key=lambda r: [int(x) for x in r["version"].split(".")])
    if not device:
        plain = [int(name[7:]) for runtime in runtimes for name in device_names(runtime)
                 if name.startswith("iPhone ") and name[7:].isdigit()]
        device = f"iPhone {max(plain)}" if plain else "iPhone"
    return device, next((r for r in reversed(runtimes) if device in device_names(r)), None)


def require_runtime(listed, device):
    device, runtime = kind_of_simulator(listed, device)
    if not runtime:
        raise Refused(f'no iOS simulator runtime here has an {device}. `xcodebuild -downloadPlatform iOS` gets one, or set '
                      f'"device" in {HOME}/config.json')
    return device, runtime["identifier"]


def simulator(n):
    """The id of lane n's simulator, made the first time, and again for another device or iOS. Never one that a person uses."""
    c = config.mac()
    if c["devices"]:
        return c["devices"][int(n) - 1]
    listed = json.loads(simctl("list", "-j").stdout)
    device, newest = require_runtime(listed, c["device"])
    name, kind = f'{c["name"]} {n}', next(d["identifier"] for d in listed["devicetypes"] if d["name"] == device)
    fit, old = [], []
    for ios, some in listed["devices"].items():
        for one in some:
            if one["name"] != name:
                continue
            if ios == newest and one.get("deviceTypeIdentifier", kind) == kind:
                fit.append(one)
            else:
                old.append(one)
    udid = fit[0]["udid"] if fit else simctl("create", name, kind, newest).stdout.strip()
    for one in old:
        discard(one, n)
    return udid


def held_elsewhere(lanes, number, udid):
    return any(lane["job"] and lane.get("udid") == udid for n, lane in lanes.items() if n != number)


def discard(one, n):
    """Retire a replaced simulator. Another lane may still hold it via "devices", or another queue may use its name.
    Wait for its runtime to mount after a Mac restart."""
    with locked() as (state, _):
        lanes = state["lanes"]
        held = held_elsewhere(lanes, n, one["udid"])
        last = lanes.get(n, {}).get("udid") == one["udid"]
    if held or one["udid"] in config.mac()["devices"] or not one.get("isAvailable", True):
        return
    if last or one.get("state") == "Shutdown":
        with contextlib.suppress(subprocess.SubprocessError):
            delete(one["udid"])


def delete(udid):
    simctl("delete", udid)
    shutil.rmtree(SERVICES + udid, ignore_errors=True)   # simctl leaves it


def join(pid, want, what, tag=None, yield_dir=None):
    begun = started_at(pid)
    if not begun:
        raise Refused(f"no process {pid}")
    with locked() as (state, now):
        job = core.join(state, now, config.session(), want, pid=pid, pid_started=begun, what=what, tag=tag, yield_dir=yield_dir,
                        who=os.path.basename(os.getcwd()), told=[])
    off_later()   # a job that is killed can't do it at its end
    return job


def wait(job_id, stop=lambda: False, say=None):
    """(lane, simulator id) once it has one it wasn't told of, or None when it has all it wanted."""
    last, said = None, 0
    while True:
        with locked() as (state, now):
            job = state["jobs"].get(job_id)
            if not job:
                raise Refused(f"no job {job_id}")
            mine = core.lanes_of(state, job_id)
            job["told"] = [n for n in job["told"] if n in mine]
            fresh = [n for n in mine if n not in job["told"]]
            satisfied = len(mine) >= job["want"] or job.get("closed")
            look = not fresh and not satisfied and must_look(state, now)
        if fresh:
            number = fresh[0]
            try:
                udid = simulator(number)   # takes a second, or ten: a caller stopped meanwhile was told nothing
            except Exception:
                give(job_id, number, True)
                raise
            with locked() as (state, now):
                if number not in core.lanes_of(state, job_id):
                    continue
                if not held_elsewhere(state["lanes"], number, udid):
                    state["lanes"][number]["udid"] = udid
                    state["jobs"][job_id]["told"].append(number)
                    return number, udid
                hand_back(state, now, number, True)   # "devices" changed while another lane held this simulator
            satisfied = False
        if satisfied or stop():
            return None
        elapsed = now - job["joined"]
        if say and elapsed >= 3 and not core.lanes_of(state, job_id):
            line = core.in_line(state, now)
            place = next((i for i, j in enumerate(line, 1) if j["id"] == job_id), None)
            busy = core.busy(state)
            if place and (last != (place, busy) or now - said >= 60):
                suffix = "th" if 11 <= place % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(place % 10, "th")
                c = config.mac()
                why = no_more(state, c)
                detail = (f"{busy} of {c['lanes']} busy{why}. It starts by itself; starting again gains nothing."
                          if last is None else f"{ago(elapsed)} so far{why}")
                say(f"waiting for a simulator: {place}{suffix} in line, {detail}")
                last, said = (place, busy), now
        if look:
            look_for_room()
        time.sleep(0.3)   # a look costs 0.7 ms


def want(job_id, count):
    with locked() as (state, _):
        state["jobs"][job_id]["want"] = count


def ready(job_id, n):
    with locked() as (state, _):
        if n in core.lanes_of(state, job_id):
            core.opened(state, n)


def give(job_id, n, broken=False):
    with locked() as (state, now):
        if n in core.lanes_of(state, job_id):
            state["jobs"][job_id]["told"] = [t for t in state["jobs"][job_id]["told"] if t != n]
            hand_back(state, now, n, broken)


def enough(job_id):
    with locked() as (state, now):
        job = state["jobs"].get(job_id)
        if not job:
            return
        for n in core.lanes_of(state, job_id):
            if n not in job["told"]:   # came just as the caller stopped asking
                hand_back(state, now, n)
        job["want"] = max(1, len(job["told"]))
        job["closed"] = True


def turn(name, command, say=None):
    lock = take_turn(name, say)
    os.set_inheritable(lock.fileno(), True)   # the command is this process from here on, and holds the lock until it ends
    os.execvp(command[0], command)


def take_turn(name, say=None):
    if not name or "/" in name:
        raise Refused(f"a turn's name can't be {name!r}")
    config.ensure_home()
    lock = open(f"{HOME}/turn-{name}", "a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        if say:
            lock.seek(0)
            try:
                holder = json.load(lock)
                who = f"{holder['folder']} (pid {holder['pid']}) has had it for {ago(time.time() - holder['start'])}"
            except (ValueError, TypeError, KeyError):   # held by an older copy, or still being written
                who = "another command has it"
            say(f"waiting for the {name} turn: {who}. This one starts by itself.")
        fcntl.flock(lock, fcntl.LOCK_EX)
    if not os.path.exists(lock.name) or not os.path.samefile(lock.fileno(), lock.name):
        lock.close()
        raise Refused("ios-slim was uninstalled while waiting for the turn; install it again")
    lock.truncate(0)
    json.dump(dict(pid=os.getpid(), folder=os.path.basename(os.getcwd()), start=time.time()), lock)
    lock.flush()
    return lock


def done(job_id, say=None):
    """Ends the job. A session that had most of the simulators lately while another waited is told so, in its own output."""
    with locked() as (state, now):
        job = state["jobs"].get(job_id)
        finish(state, now, job_id)
        waiting = [j for j in core.in_line(state, now) if job and j["session"] != job["session"] and not core.lanes_of(state, j["id"])]
        note = None
        if say and waiting:
            total = sum(core.used(state, s, now) for s in state["usage"]) or 1
            share = 100 * core.used(state, job["session"], now) / total
            if share > 50:
                longest = min(waiting, key=lambda j: j["joined"])
                note = (f"your session has had {share:.0f}% of the simulator time lately, and {longest['who']} has waited "
                        f"{ago(now - longest['joined'])}. Run only the classes you touched until it's through.")
    off_later()   # the timer may have been stopped, or `off` set, since this job came
    if note:
        say(note)


def off():
    """Shuts down the simulators nobody has."""
    with locked() as (state, _):
        shut(state)


def named(one, c):
    return re.fullmatch(re.escape(c["name"]) + r" [1-9]\d*", one["name"])


def shut(state):
    """Keep the lock through shutdown. Ask simctl: a run killed during boot can leave an unrecorded simulator."""
    c, lanes = config.mac(), state["lanes"]
    # By name too: one given out just now has no id here yet.
    held = set()
    for n, lane in lanes.items():
        if lane["job"]:
            held.update((f'{c["name"]} {n}', lane.get("udid")))
    listed = json.loads(simctl("list", "devices", "booted", "-j").stdout)
    for group in listed["devices"].values():
        for one in group:
            if not named(one, c) or one["udid"] in c["devices"] or {one["udid"], one["name"]} & held:
                continue
            with contextlib.suppress(subprocess.SubprocessError):   # another command may have shut it down
                simctl("shutdown", one["udid"])
    for n in [n for n, lane in lanes.items() if not lane["job"] and not c["devices"]]:
        del lanes[n]


def simctl(*words, timeout=60, check=True, supervised=False):
    """`supervised`: it ends when we do. A simulator that somebody else has by then must not be booted or shut down by us."""
    command = ["xcrun", "simctl", *words]
    if supervised:
        code, output = child.run(command, timeout=timeout, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return subprocess.CompletedProcess(words, code, output, "")
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=check)


def off_later():
    """Idle simulators cost 0.5-1 GB each. Start one shutdown timer up front: a killed job can't start it at the end."""
    c = config.mac()
    if not c["off"] or c["devices"]:
        return
    command = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "ios-slim")
    with locked() as (state, _):
        timer = state.get("timer")
        if timer and started_at(timer["pid"]) == timer["started"]:
            return
        countdown = 'n=$1; while [ "${n:-0}" -gt 0 ]; do sleep "$n"; n=$("$2" "$3" off --later); done'
        timer = subprocess.Popen(["/bin/sh", "-c", countdown, "ios-slim", str(c["off"]), sys.executable, command],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        state["timer"] = {"pid": timer.pid, "started": started_at(timer.pid)}


def off_now():
    """The timer's question: shuts them down if the time has come. In how many seconds to ask again; 0: never."""
    c = config.mac()
    with locked() as (state, now):
        if c["off"] and not c["devices"]:   # either may have changed since the timer started, and named ones are the user's
            if state["jobs"]:
                return c["off"]
            left = c["off"] - (now - state.get("ended", 0))
            if left > 0:
                return int(left) + 1
            shut(state)
        state["timer"] = None   # the next job starts another
        return 0


def ago(seconds):
    return f"{seconds:.0f} s" if seconds < 90 else f"{seconds / 60:.0f} min"


def view():
    with locked() as (state, now):
        pass
    c = config.mac()
    room, session = state.get("room") or {}, config.session()
    busy = core.busy(state)
    lines = [f"{busy} busy, {len(state['lanes'])} on, {c['lanes']} at most"]
    limit, why = cap(c)
    if why:
        lines.append(f"  {limit} at most for now: {why}")
    elif room.get("why") and now - room["at"] < ROOM_FOR and core.in_line(state, now):
        lines.append(f"  no more for now: {room['why']}")

    def who(job):
        return job["who"][:30] + (" (you)" if job["session"] == session else "")

    for n, lane in sorted(state["lanes"].items(), key=lambda x: int(x[0])):
        job = state["jobs"].get(lane["job"]) if lane["job"] else None
        if not job:
            lines.append(f"  {n}  free")
            continue
        if lane["opening"]:
            what = "starting"
        elif lane["yielding"]:
            what = "gives way soon"
        else:
            what = ago(now - lane["since"])
        lines.append(f"  {n}  {who(job)}  {job['what'][:44]}  {what}")
    for place, job in enumerate([j for j in core.in_line(state, now) if not core.lanes_of(state, j["id"])], 1):
        lines.append(f"  next {place}  {who(job)}  {job['what'][:44]}  waiting {ago(now - job['joined'])}")
    shares = {j["session"]: who(j) for j in state["jobs"].values()}
    if len(shares) > 1:
        total = sum(core.used(state, s, now) for s in shares) or 1
        lines.append("  lately: " + "   ".join(f"{name} {100 * core.used(state, s, now) / total:.0f}%" for s, name in shares.items()))
    return "\n".join(lines)
