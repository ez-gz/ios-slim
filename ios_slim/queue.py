"""This Mac's simulators, and its named turns, shared by everything that needs one.

There is no server. Every call takes a short lock, clears away callers that died, decides who is next and saves. A job is its
caller's process: when that goes, however it goes, its simulators are free again, once child.py has had time to stop what used
them (GRACE). The rules are in core.py; whether the Mac has room for one more is machine.py's.
"""
import contextlib, ctypes, fcntl, json, os, re, shutil, subprocess, sys, time

from . import child, config, core, machine

HOME = config.HOME
STATE = HOME + "/state.json"
TIGHT = 15         # below this much free memory only one may be busy
ROOM_FOR = 6.0      # seconds a reading of the Mac is good for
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
    """When the process began, or None if there is no such process: a pid by itself may be somebody else's by now. Asked of
    the kernel: every waiting job asks about every other one, and a `ps` for each was 40 processes a second."""
    info = (ctypes.c_uint32 * 34)()   # struct proc_bsdinfo: [1] is the state (5: a zombie), then the start: seconds at 120, microseconds at 128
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
        has_room = now - room.get("at", 0) < ROOM_FOR and (room["ok"] or late and room.get("healthy", False))
        core.schedule(state, now, has_room, [str(n + 1) for n in range(c["lanes"])], cap(c)[0])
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
        state["ended"] = now


def hand_back(state, now, n, broken=False):
    """With the word that this lane is wanted, if its runner hasn't read it: another lane's runner would answer it."""
    lanes = state["lanes"]
    job = state["jobs"].get((lanes.get(n) or {}).get("job")) or {}
    if job.get("yield_dir"):
        asked = [m for m in core.lanes_of(state, job["id"]) if lanes[m]["yielding"]]
        read = [m for m in asked if lanes[m].get("said") and not os.path.exists(f"{job['yield_dir']}/yield-{m}")]
        if read and n not in read and not broken and not lanes[n]["opening"]:   # its runner has read another one's: they change places
            if n in asked:
                with contextlib.suppress(OSError):   # some runner has just read that one too
                    os.rename(f"{job['yield_dir']}/yield-{n}", f"{job['yield_dir']}/yield-{read[0]}")
            else:
                lanes[n]["yielding"], lanes[read[0]]["yielding"], lanes[read[0]]["said"] = True, False, False
        with contextlib.suppress(OSError):
            os.remove(f"{job['yield_dir']}/yield-{n}")
    core.give_back(state, now, n, broken)


def tell_yields(state):
    """A runner looks for DIR/yield-... before each class or test it takes, and removes the one it answers. Said once: written again
    while that runner is still packing up, it would send a second one home."""
    for n, lane in state["lanes"].items():
        folder = lane["job"] and state["jobs"][lane["job"]].get("yield_dir")
        if folder and os.path.isdir(folder):
            path = f"{folder}/yield-{n}"
            if lane["yielding"]:
                if not lane.get("said"):
                    open(path, "a").close()
            else:
                with contextlib.suppress(FileNotFoundError):
                    os.remove(path)
        lane["said"] = lane["yielding"]


def cannot_open(state, c):
    if any(lane["opening"] for lane in state["lanes"].values()):
        return "another simulator is starting"
    if len(state["lanes"]) >= c["lanes"]:
        return f"all {c['lanes']} are on"
    limit, why = cap(c)
    if core.busy(state) >= limit:
        return why


def no_more(state, c):
    """The end of a sentence that says why no other simulator opens just now. Empty if all are on or nothing is known."""
    why = len(state["lanes"]) < c["lanes"] and (cannot_open(state, c) or (state.get("room") or {}).get("why"))
    return f"; no more for now: {why}" if why else ""


def must_look(state, now):
    """Whether a new simulator is what's missing and nobody has just read the Mac. Then the caller does."""
    room = state.get("room") or {"at": 0}
    if cannot_open(state, config.mac()) or now - room["at"] < ROOM_FOR - 1:
        return False
    state["room"] = {"ok": False, "why": room.get("why") or "reading the Mac", "at": now}
    return True


def look_for_room():
    """Reads the Mac: ~4 s, so not while holding the lock."""
    c = config.mac()
    out = subprocess.run([sys.executable, "-I", os.path.dirname(os.path.abspath(__file__)) + "/machine.py", "--check",
                          "--idle", str(c["idle"]), "--free", str(c["free"])], capture_output=True, text=True)
    why = out.stdout.strip()
    if out.returncode and not why:
        why = f"machine.py, which reads the Mac, crashed: {(out.stderr.strip().splitlines() or [out.returncode])[-1]}"
    with locked() as (state, now):
        state["room"] = {"ok": out.returncode == 0, "healthy": out.returncode != 3, "why": why, "at": now}


def kind_of_simulator(listed, device):
    """(the device's name, the newest iOS runtime that has it or None), from what `simctl list -j` says."""
    device_names = lambda r: [d["name"] for d in r.get("supportedDeviceTypes", [])]
    runtimes = sorted((r for r in listed.get("runtimes", []) if r["isAvailable"] and ".iOS-" in r["identifier"]),
                      key=lambda r: [int(x) for x in r["version"].split(".")])
    if not device:
        plain = [int(name[7:]) for r in runtimes for name in device_names(r) if name.startswith("iPhone ") and name[7:].isdigit()]
        device = f"iPhone {max(plain)}" if plain else "iPhone"
    return device, next((r for r in reversed(runtimes) if device in device_names(r)), None)


def simulator(n):
    """The id of lane n's simulator, made the first time, and again for another device or iOS. Never one that a person uses."""
    c = config.mac()
    if c["devices"]:
        return c["devices"][int(n) - 1]
    listed = json.loads(simctl("list", "-j").stdout)
    device, runtime = kind_of_simulator(listed, c["device"])
    if not runtime:
        raise Refused(f'no iOS simulator runtime here has an {device}. `xcodebuild -downloadPlatform iOS` gets one, or set '
                      f'"device" in {HOME}/config.json')
    newest = runtime["identifier"]
    name, kind = f'{c["name"]} {n}', next(d["identifier"] for d in listed["devicetypes"] if d["name"] == device)
    fit, old = [], []
    for ios, some in listed["devices"].items():
        for one in some:
            if one["name"] == name:
                (fit if ios == newest and one.get("deviceTypeIdentifier", kind) == kind else old).append(one)
    udid = fit[0]["udid"] if fit else simctl("create", name, kind, newest).stdout.strip()
    for one in old:
        discard(one, n)
    return udid


def discard(one, n):
    """Deletes what lane n, which the caller has, used to be. Not if another lane has it, from a time when "devices" listed it.
    Nor if it is on and wasn't this lane's last: another queue may use the same name. A later call does, once it is off. Nor if
    its iOS isn't available, which after a restart of the Mac takes a minute."""
    with locked() as (state, _):
        lanes = state["lanes"]
        held = any(lane["job"] and lane.get("udid") == one["udid"] for m, lane in lanes.items() if m != n)
        last = lanes.get(n, {}).get("udid") == one["udid"]
    if not held and one.get("isAvailable", True) and (last or one.get("state") == "Shutdown"):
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
            enough = len(mine) >= job["want"] or job.get("closed")
            look = not fresh and not enough and must_look(state, now)
        if fresh:
            try:
                udid = simulator(fresh[0])   # takes a second, or ten: a caller stopped meanwhile was told nothing
            except Exception:
                give(job_id, fresh[0], True)
                raise
            with locked() as (state, now):
                if fresh[0] not in core.lanes_of(state, job_id):
                    continue
                twice = any(lane["job"] and lane.get("udid") == udid for n, lane in state["lanes"].items() if n != fresh[0])
                if twice:   # "devices" was changed while somebody has it under another number
                    hand_back(state, now, fresh[0], True)
                else:
                    state["lanes"][fresh[0]]["udid"] = udid
                    state["jobs"][job_id]["told"].append(fresh[0])
            if not twice:
                return fresh[0], udid
            enough = False
        if enough or stop():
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
        for n in core.lanes_of(state, job_id) if job else []:
            if n not in job["told"]:   # came just as the caller stopped asking
                hand_back(state, now, n)
        if job:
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
    """While the lock is held: nobody gets one that is on its way down. simctl says which there are, not our own notes: a run
    that was killed while its simulator booted has left one that isn't in them. Those in "devices" are the user's and stay on."""
    c, lanes = config.mac(), state["lanes"]
    # By name too: one given out just now has no id here yet.
    held = {key for n, lane in lanes.items() if lane["job"] for key in (f'{c["name"]} {n}', lane.get("udid"))}
    listed = json.loads(simctl("list", "devices", "booted", "-j").stdout)
    for one in (one for some in listed["devices"].values() for one in some):
        if named(one, c) and one["udid"] not in c["devices"] and not {one["udid"], one["name"]} & held:
            with contextlib.suppress(subprocess.SubprocessError):   # another command may have shut it down
                simctl("shutdown", one["udid"])
    for n in [n for n, lane in lanes.items() if not lane["job"] and not c["devices"]]:
        del lanes[n]


def simctl(*words, timeout=60, check=True, supervised=False):
    """`supervised`: it ends when we do. A simulator that somebody else has by then must not be booted or shut down by us."""
    if supervised:
        return subprocess.CompletedProcess(words, *child.run(["xcrun", "simctl", *words], timeout=timeout, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True), "")
    return subprocess.run(["xcrun", "simctl", *words], capture_output=True, text=True, timeout=timeout, check=check)


def off_later():
    """Starts the timer that shuts them down when nobody has used them for a while: they cost 0.5-1 GB each. The first job
    does, not the last: one that is killed does nothing at its end. There is one timer, a `sleep` that then asks `off_now`."""
    c = config.mac()
    if not c["off"] or c["devices"]:
        return
    command = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "ios-slim")
    with locked() as (state, _):
        timer = state.get("timer")
        if timer and started_at(timer["pid"]) == timer["started"]:
            return
        timer = subprocess.Popen(["/bin/sh", "-c", 'n=$1; while [ "${n:-0}" -gt 0 ]; do sleep "$n"; n=$("$2" "$3" off --later); done', "ios-slim",
                                  str(c["off"]), sys.executable, command],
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
        what = "starting" if lane["opening"] else "gives way soon" if lane["yielding"] else ago(now - lane["since"])
        lines.append(f"  {n}  {who(job)}  {job['what'][:44]}  {what}")
    for place, job in enumerate([j for j in core.in_line(state, now) if not core.lanes_of(state, j["id"])], 1):
        lines.append(f"  next {place}  {who(job)}  {job['what'][:44]}  waiting {ago(now - job['joined'])}")
    shares = {j["session"]: who(j) for j in state["jobs"].values()}
    if len(shares) > 1:
        total = sum(core.used(state, s, now) for s in shares) or 1
        lines.append("  lately: " + "   ".join(f"{name} {100 * core.used(state, s, now) / total:.0f}%" for s, name in shares.items()))
    return "\n".join(lines)
