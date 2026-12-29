"""Who gets which simulator. Pure: no clock, no processes, no files. queue.py feeds it and saves the result.

A lane is one simulator. A job wants between 1 and `want` lanes. Rules, in order:
  1. A job with no lane comes before a job that wants another one.
  2. Between jobs, the session that has used the least lane time lately goes first (it halves every hour), then who came first.
  3. No free lane and somebody has none: the session holding the most gives one back at the end of its current class, but
     never its last. Nothing is killed for fairness.
  4. A new lane opens only while the Mac has room, one at a time.
  5. No more than `cap` lanes are busy. When it drops, the job holding the most gives them back one by one. Short of memory
     it is 1: this is what keeps the Mac alive; everything else is about speed.
"""
HALF_LIFE = 3600.0


def new_state():
    return {"lanes": {}, "jobs": {}, "usage": {}, "next": 1}


def decayed(entry, now):
    return entry["sec"] * 0.5 ** (max(0.0, now - entry["at"]) / HALF_LIFE)


def charge(state, session, seconds, now):
    entry = state["usage"].get(session, {"sec": 0.0, "at": now})
    state["usage"][session] = {"sec": decayed(entry, now) + seconds, "at": now}


def used(state, session, now):
    """Lane time lately, with what it is holding right now."""
    total = decayed(state["usage"][session], now) if session in state["usage"] else 0.0
    for lane in state["lanes"].values():
        job = state["jobs"].get(lane["job"]) if lane["job"] else None
        if job and job["session"] == session:
            total += now - lane["since"]
    return total


def join(state, now, session, want=1, **about):
    job_id = str(state["next"])
    state["next"] += 1
    state["jobs"][job_id] = dict(about, id=job_id, session=session, want=max(1, want), joined=now)
    return job_id


def busy(state):
    return sum(bool(lane["job"]) for lane in state["lanes"].values())


def lanes_of(state, job_id):
    return sorted((n for n, lane in state["lanes"].items() if lane["job"] == job_id), key=int)


def give_back(state, now, n, broken=False):
    """The job is through with lane n. A broken one is forgotten, so that the next use of the number boots it again."""
    lane = state["lanes"].get(n)
    if not lane or not lane["job"]:
        return
    job = state["jobs"].get(lane["job"])
    if job:
        charge(state, job["session"], now - lane["since"], now)
        # Asked for one, a job gives whichever comes free first: that settles it.
        asked = [m for m in lanes_of(state, job["id"]) if state["lanes"][m]["yielding"]]
        if asked and n not in asked:
            state["lanes"][asked[0]]["yielding"] = False
    if broken or lane["opening"]:
        del state["lanes"][n]
    else:
        lane.update(job=None, since=now, yielding=False)


def leave(state, now, job_id):
    for n in lanes_of(state, job_id):
        give_back(state, now, n)
    state["jobs"].pop(job_id, None)


def opened(state, n):
    if n in state["lanes"]:
        state["lanes"][n]["opening"] = False


def in_line(state, now):
    """Jobs that could use a lane, the next one first."""
    held = {j: len(lanes_of(state, j)) for j in state["jobs"]}
    jobs = [j for j in state["jobs"].values() if held[j["id"]] < j["want"] and not j.get("closed")]
    # A job told to give a lane back doesn't get another while someone has none: it would only be asked again.
    return sorted(jobs, key=lambda j: (held[j["id"]] > 0, used(state, j["session"], now), j["joined"], int(j["id"])))


def schedule(state, now, room, provisioned, cap=99):
    """Hands out what is free. `room`: the Mac can take one more simulator. `provisioned`: lane numbers that exist.
    `cap`: how many may be busy at once just now."""
    granted = []
    for n in state["lanes"].keys() - set(provisioned):
        if not state["lanes"][n]["job"]:
            del state["lanes"][n]
    while True:
        line = in_line(state, now)
        if not line or busy(state) >= cap:
            break
        job = line[0]
        free = [n for n, lane in state["lanes"].items() if not lane["job"]]
        if free:
            # The one used for the same project last: its database is the likeliest to be right already.
            n = min(free, key=lambda n: (state["lanes"][n].get("tag") != job.get("tag"), int(n)))
            state["lanes"][n].update(job=job["id"], since=now, yielding=False, tag=job.get("tag"))
        else:
            unopened = [n for n in provisioned if n not in state["lanes"]]
            if not room or not unopened or any(lane["opening"] for lane in state["lanes"].values()):
                break
            n = min(unopened, key=int)
            state["lanes"][n] = {"job": job["id"], "since": now, "opening": True, "yielding": False, "tag": job.get("tag")}
        granted.append((job["id"], n))
    ask_back(state, now, cap)
    return granted


def ask_back(state, now, cap=99):
    """Marks one lane per job that has none, less those already on their way back; and one at a time over the cap."""
    without = [j for j in state["jobs"] if not lanes_of(state, j) and not state["jobs"][j].get("closed")]
    coming = [n for n, lane in state["lanes"].items() if lane["yielding"]]
    over = busy(state) > cap
    for _ in range(max(len(without), 1 if over else 0) - len(coming)):
        left = {j: [n for n in lanes_of(state, j) if not state["lanes"][n]["yielding"]] for j in state["jobs"]}
        donors = [j for j in left if len(left[j]) > 1]
        if not donors:
            return
        by_session = {}
        for j in left:
            session = state["jobs"][j]["session"]
            by_session[session] = by_session.get(session, 0) + len(left[j])
        most = max(donors, key=lambda j: (by_session[state["jobs"][j]["session"]], len(left[j]), int(j)))
        state["lanes"][max(left[most], key=int)]["yielding"] = True
    # Nobody is short any more: a class that hasn't ended yet needn't give its lane up.
    if not without and not over:
        for n in coming:
            state["lanes"][n]["yielding"] = False
