"""Turns off the iOS services tests don't need, before the simulator boots, except for its very first boot.

One simulator, two minutes after a boot: 208 processes and 9.0 GB with everything on, 113 and 3.8 GB without. That was
on a macOS with a bug that keeps simulators from sharing memory. Without the bug: 0.9 GB slim, stock not measured.

A simulator's launchd reads which services are off from a file in /private/var/tmp when it starts, so writing them there
first costs one boot, instead of a boot, 80 launchctl calls and a restart. The idea is simslim's
(github.com/MobAI-App/simslim, MIT), as is part of the list. Apple doesn't document the file: what a boot ignores is stopped
with launchctl afterwards. `simctl erase` keeps the file, `simctl clone` doesn't copy it. `simctl boot --disabledJob` is
meant for this and does nothing.

Not on the list, each for a reason. Before adding one, boot with it off and look at the simulator's processes: something may
ask for it for ever.
  sleepd: with it off SpringBoard retried it 1,000 times a second, a whole core plus another in logging.
  gamed: Xcode asks for it at every app launch a test makes, and waited 10 s each time.
  companionappd, companionmessagesd, eventkitsyncd, nanoappregistryd, nanomapscd, NPKCompanionAgent: iOS turns them back on
    at every boot.
  contacts, photos (assetsd), location, the share sheet, speech, notifications, the store, accounts, the keyboard,
    testmanagerd: apps or XCTest use them.
"""
import argparse, concurrent.futures, contextlib, functools, json, os, plistlib, re, subprocess, time

from . import config, queue

GROUPS = {
    "widgets": "chronod PosterBoard liveactivitiesd",
    "news": "newsd tipsd ap.promotedcontentd",
    "wallet": "financed passd merchantd",
    "mail": "email.maild icloudmailagent",
    "calendar": "remindd calaccessd dataaccess.dataaccessd",
    "home": "homed",
    "health": "healthd healthappd finhealthd activityawardsd activitysharingd fitcore",
    "watch": "nanotimekitcompaniond bulletindistributord addressbooksyncd pairedsyncd replicatord",
    "siri": "assistantd assistant_cdmd siri.context.service siriactionsd siriinferenced siriknowledged voicebankingd parsec-fbf linkd",
    "intelligence": "intelligenceflowd intelligencetasksd intelligenceplatformd modelmanagerd modelcatalogd generativeexperiencesd "
                    "GenerativeFunctions.agentstored suggestd biomesyncd",
    "search": "searchd hybridsearchd spotlightknowledged.updater fileindexerd",
    "photo-analysis": "photoanalysisd mediaanalysisd",
    "screen-time": "ScreenTimeAgent ScreenTimeSettingsAgent UsageTrackingAgent FamilyControlsAgent familycircled deviceaccessd",
    "media": "itunescloudd medialibraryd tvremoted videosubscriptionsd",
    "web": "WebBookmarks.webbookmarksd Safari.passwordbreachd ClipServices.clipserviced",
    "calls": "telephonyutilities.callservicesd identityservicesd ids_simd facetimemessagestored imautomatichistorydeletionagent",
    "icloud": "cloudd syncdefaultsd followupd ind",
    "identity": "coreidvd idcredd devicecheckd",
    # announced reads notifications aloud, and asks for rapportd without end while that is off: 0.1 cores, and as much in launchd.
    "nearby": "rapportd announced findmy.findmylocated",
    "clock": "mobiletimerd navd Maps.mapssyncd",
    "statistics": "triald sensorkitd geoanalyticsd feedbackd accessibility.axassetsd",
    # Listens to every log line of the simulator from its first second: 2.2 of the 10.9 s of CPU a simulator's services used in
    # a minute of tests. `log show` works without it, `log stream` doesn't.
    "logging": "diagnosticd",
    # Have nothing to do in a simulator, quit, and are started again every 10 s for as long as it is on.
    "restarting": "managedappdistributiond proactiveeventtrackerd mlhostd",
}
# What an app that links one of these needs left on.
FRAMEWORKS = {
    "WidgetKit": "widgets", "ActivityKit": "widgets", "PassKit": "wallet", "FinanceKit": "wallet", "EventKit": "calendar",
    "EventKitUI": "calendar", "HomeKit": "home", "HealthKit": "health", "HealthKitUI": "health", "WatchConnectivity": "watch",
    "Intents": "siri", "IntentsUI": "siri", "AppIntents": "siri", "FoundationModels": "intelligence",
    "CoreSpotlight": "search", "FamilyControls": "screen-time", "DeviceActivity": "screen-time", "ManagedSettings": "screen-time",
    "MediaPlayer": "media", "MusicKit": "media", "CallKit": "calls", "CloudKit": "icloud", "DeviceCheck": "identity",
    "NearbyInteraction": "nearby", "MultipeerConnectivity": "nearby", "AlarmKit": "clock", "AppClip": "web",
    "SensorKit": "statistics",
}


JOBS = {job for jobs in GROUPS.values() for job in jobs.split()}
KEEP = set(GROUPS) | JOBS | {"com.apple." + job for job in JOBS}


def labels(keep=()):
    """Every service that goes off, less what is kept: a group's name, or one service's with or without com.apple."""
    unknown = [k for k in keep if k not in KEEP]
    if unknown:
        raise SystemExit(f"ios-slim: nothing called {', '.join(unknown)} to keep; `ios-slim slim --list` has the names")
    kept = {k.removeprefix("com.apple.") for k in keep}
    return {"com.apple." + job for group, jobs in GROUPS.items() if group not in kept for job in jobs.split() if job not in kept}


def needs(app):
    """The groups an app needs, by the frameworks its binaries load."""
    found = set()
    for folder in [app] + [os.path.join(app, "Frameworks", f) for f in config.list_dir(app + "/Frameworks")]:
        name = os.path.splitext(os.path.basename(folder))[0]
        with contextlib.suppress(OSError, ValueError, plistlib.InvalidFileException):
            with open(folder + "/Info.plist", "rb") as f:
                name = plistlib.load(f).get("CFBundleExecutable", name)
        for binary in (os.path.join(folder, name), os.path.join(folder, name + ".debug.dylib")):
            if os.path.isfile(binary):
                out = subprocess.run(["otool", "-L", binary], capture_output=True, text=True).stdout
                found |= {FRAMEWORKS[f] for f in re.findall(r"/(\w+)\.framework/", out) if f in FRAMEWORKS}
    if any(name.endswith(".appex") for name in config.list_dir(app + "/PlugIns")):
        found.add("widgets")
    return sorted(found)


simctl = functools.partial(queue.simctl, timeout=600, check=False)


def device(udid):
    for devices in json.loads(simctl("list", "devices", "-j", check=True).stdout)["devices"].values():
        for one in devices:
            if one["udid"] == udid:
                return one
    raise SystemExit(f"ios-slim: no simulator {udid}")


def _store(udid):
    return f"{queue.SERVICES}{udid}/disabled.plist"


def _read(udid):
    try:
        with open(_store(udid), "rb") as f:
            return plistlib.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, plistlib.InvalidFileException) as error:
        raise RuntimeError(f"{_store(udid)} isn't what it was in the iOS versions ios-slim knows ({error}), so ios-slim leaves it alone and can't use this simulator. Please report it: {config.ISSUES}. Until then use `xcodebuild test`")


def _write(udid, off):
    """Turns these off and the rest of our list on, also what somebody else had turned off of it. What isn't on our list stays as it is."""
    path, old = _store(udid), _read(udid)
    new = {**old, **{label: label in off for label in labels()}}
    if new != old:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path + ".new", "wb") as f:
            plistlib.dump(new, f)
        os.replace(path + ".new", path)


def _wait_booted(udid):
    # After a restart of the Mac the iOS runtime takes up to a minute to mount, and booting fails until it has.
    for attempt in range(12):
        out = simctl("bootstatus", udid, "-b", supervised=True)
        if out.returncode == 0:
            return
        time.sleep(5)
    raise RuntimeError(f"simulator {udid} did not boot: {(out.stdout + out.stderr).strip()[-300:]}")


def shared_keep(keep):
    """What any project on this Mac has asked to keep. The queue lends the same simulators to all of them, and changing the
    services costs a restart: this way it happens once for each new need, not every time the project changes."""
    labels(keep)   # refuse a typo before sharing it
    path = config.HOME + "/keep.json"
    try:
        with open(path) as f:
            saved = KEEP.intersection(json.load(f))
    except (OSError, ValueError, TypeError):
        saved = set()
    if not set(keep) <= saved:
        saved |= set(keep)
        config.ensure_home()
        with open(path + f".{os.getpid()}", "w") as f:
            json.dump(sorted(saved), f)
        os.replace(path + f".{os.getpid()}", path)
    return sorted(saved)


def boot(udid, keep=(), slim=True, say=lambda text: None, manual=False):
    """Boots it slim, or makes a booted one so. Returns once it can be used.

    A new one first boots with everything on. In its first minutes iOS sets itself up and writes thousands of log lines a
    second, and with the log service off each of them asks launchd for it and waits. That held up runningboardd until app
    launches hung for 20 s and more, and the next boot had it still. It is also where simslim saw Spotlight grow without end
    if Siri's assistantd was off (iOS 26.4)."""
    off = labels(keep) if slim else set()
    one = device(udid)
    if manual and udid != os.environ.get("SIM_UDID"):
        c = config.mac()
        if udid in c["devices"] or queue.named(one, c):
            raise queue.Refused("ios-slim looks after this simulator. Run `ios-slim test --without slim` for every service")
    booted = one["state"] == "Booted"
    new = not os.path.exists(one["dataPath"] + "/Library/SpringBoard")
    if one["state"] == "Booting":   # whoever began it was stopped
        _wait_booted(udid)
        booted = True
    if off and new and not booted:
        _write(udid, set())   # an erased one still has its old list
        _wait_booted(udid)
        booted = True
    if booted:
        store = _read(udid)
        lacking, extra = [label for label in labels() - off if store.get(label)], [label for label in off if not store.get(label)]
        # A few that should be off but aren't: iOS turned them on again as it booted (three do in iOS 26.5), and would after a restart too.
        if lacking or len(extra) > 9:
            if not new:
                say(f"restarting the simulator to change {len(lacking) + len(extra)} services")
            simctl("shutdown", udid, supervised=True)
            booted = False
    if not booted:
        _write(udid, off)
        _wait_booted(udid)
    if off:
        _stop_strays(udid, off, say)


def _still_on(udid, off):
    """{"domain/service": whether it runs} of those that launchd lists all the same: it doesn't list one that is off. None if its
    answer can't be read."""
    found, read = {}, 0
    for domain in (f"user/{os.getuid()}", "system"):
        _, section, listed = simctl("spawn", udid, "launchctl", "print", domain).stdout.partition("services = {")
        services = re.findall(r"^\s+(\d+)\s+\S+\s+(com\.apple\.\S+)", listed, re.M)
        read += len(services)
        if not section:
            return None
        found.update({f"{domain}/{label}": pid != "0" for pid, label in services if label in off})
    return found if read else None


def _stop_strays(udid, off, say):
    """iOS turns a few on again by itself while it is used, and some live where the file isn't read. Those are stopped."""
    on = _still_on(udid, off)
    if on is None:
        say("can't read which iOS services are on: launchctl's answer isn't what it was. It can be used all the same, maybe slower. "
            f"Please report it: {config.ISSUES}")
        return
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda target: simctl("spawn", udid, "launchctl", "bootout", target), [target for target, runs in on.items() if runs]))


def main(arguments):
    p = argparse.ArgumentParser(prog="ios-slim slim", description="Turns off what tests don't need in one simulator. It stays off across restarts.")
    p.add_argument("udid", nargs="?", metavar="UDID", help="simulator id; without one, list the groups")
    p.add_argument("--undo", action="store_true", help="turn everything on ios-slim's list back on")
    p.add_argument("--list", action="store_true", help="the groups")
    a = p.parse_args(arguments)
    if a.list or not a.udid:
        for group, jobs in GROUPS.items():
            print(f"  {group:15} {jobs}")
        return
    boot(a.udid, slim=not a.undo, say=print, manual=True)
    if a.undo:
        print("simulator: everything on ios-slim's list is on. What somebody turned off that isn't on it stays off")
        return
    off, on = labels(), _still_on(a.udid, labels())
    names = sorted({target.rpartition("/")[2] for target in on or ()})
    print(f"simulator: {len(off)} services should be off; how many are, can't be read" if on is None else
          f"simulator: {len(off) - len(names)} of {len(off)} services off" + (f"; still on: {', '.join(names)}" if names else ""))
