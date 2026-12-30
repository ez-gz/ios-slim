"""Disable unneeded iOS services before boot. Never slim the first boot or change services outside our list.
With a macOS memory-sharing bug, slimming cut 208 processes and 9 GB to 113 and 3.8 GB two minutes after boot.
Without the bug: 0.9 GB slim, stock not measured.

Writing launchd's undocumented file in /private/var/tmp saves 80 launchctl calls and a restart. Stop strays after boot.
`simctl erase` keeps the file, `simctl clone` loses it, `simctl boot --disabledJob` does nothing.
The technique and part of the list come from simslim (github.com/MobAI-App/simslim, MIT).

Before adding a service, boot without it and check for endless retries. Leave these on:
  sleepd: with it off SpringBoard retried it 1,000 times a second, a whole core plus another in logging.
  gamed: Xcode asks for it at every app launch a test makes, and waited 10 s each time.
  companionappd, companionmessagesd, eventkitsyncd, nanoappregistryd, nanomapscd, NPKCompanionAgent: iOS turns them back on
    at every boot.
  contacts, photos (assetsd), location, the share sheet, speech, notifications, the store, accounts, the keyboard,
    testmanagerd: apps or XCTest use them.
"""
import argparse, concurrent.futures, contextlib, fcntl, functools, json, os, plistlib, re, subprocess, time

from . import config, queue

AT_ONCE = 2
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
    off = set()
    for group, jobs in GROUPS.items():
        if group not in kept:
            off.update("com.apple." + job for job in jobs.split() if job not in kept)
    return off


def needs(app):
    """The groups an app needs, by the frameworks its binaries load."""
    found = set()
    for folder in [app] + [os.path.join(app, "Frameworks", f) for f in config.list_dir(app + "/Frameworks")]:
        name = os.path.splitext(os.path.basename(folder))[0]
        with contextlib.suppress(OSError, ValueError, plistlib.InvalidFileException), open(folder + "/Info.plist", "rb") as f:
            name = plistlib.load(f).get("CFBundleExecutable", name)
        for binary in (os.path.join(folder, name), os.path.join(folder, name + ".debug.dylib")):
            if os.path.isfile(binary):
                out = subprocess.run(["otool", "-L", binary], capture_output=True, text=True).stdout
                found |= {FRAMEWORKS[f] for f in re.findall(r"/(\w+)\.framework/", out) if f in FRAMEWORKS}
    for name in config.list_dir(app + "/PlugIns"):
        if name.endswith(".appex"):
            found.add("widgets")
            found.update(needs(os.path.join(app, "PlugIns", name)))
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
        raise RuntimeError(f"{_store(udid)} isn't what it was in the iOS versions ios-slim knows ({error}), "
                           "so ios-slim leaves it alone and can't use this simulator. "
                           f"Please report it: {config.ISSUES}. Until then use `xcodebuild test`")


def _write(udid, off):
    """Turns these off and the rest of our list on, also what somebody else had turned off of it. What isn't on our list stays as it is."""
    path, old = _store(udid), _read(udid)
    new = {**old, **{label: label in off for label in labels()}}
    if new != old:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path + ".new", "wb") as f:
            plistlib.dump(new, f)
        os.replace(path + ".new", path)


@contextlib.contextmanager
def _turn():
    """Two boot at a time, whoever asks. A boot takes all the CPU it gets: with six at once the first was ready after 37 s, not 3."""
    config.ensure_home()
    with contextlib.ExitStack() as files:
        slots, mine = [files.enter_context(open(f"{config.HOME}/turn-boot-{n}", "a")) for n in range(AT_ONCE)], None
        while mine is None:
            for slot in slots:
                with contextlib.suppress(BlockingIOError):
                    fcntl.flock(slot, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    mine = slot
                    break
            else:
                time.sleep(0.2)
        yield


def _wait_booted(udid):
    with _turn():
        _boot(udid)


def _boot(udid):
    # After a restart of the Mac the iOS runtime takes up to a minute to mount, and booting fails until it has.
    for _ in range(12):
        out = simctl("bootstatus", udid, "-b", supervised=True)
        if out.returncode == 0:
            return
        time.sleep(5)
    raise RuntimeError(f"simulator {udid} did not boot: {(out.stdout + out.stderr).strip()[-300:]}")


def shared_keep(keep):
    """Keep the union across projects so switching projects doesn't require a simulator restart."""
    labels(keep)   # refuse a typo before sharing it
    path = config.HOME + "/keep.json"
    saved = set()
    with contextlib.suppress(OSError, ValueError, TypeError), open(path) as f:
        saved = KEEP.intersection(json.load(f))
    if not set(keep) <= saved:
        saved |= set(keep)
        config.ensure_home()
        with open(path + f".{os.getpid()}", "w") as f:
            json.dump(sorted(saved), f)
        os.replace(path + f".{os.getpid()}", path)
    return sorted(saved)


def boot(udid, keep=(), slim=True, say=lambda text: None, manual=False):
    """Wait for a usable simulator. First boot logs thousands of lines a second. Without logging each waits on launchd,
    blocking runningboardd and hanging launches for 20 s even after reboot. With assistantd off, simslim also saw
    unbounded Spotlight growth on iOS 26.4."""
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
    """Map listed services to whether they run. Disabled services aren't listed. None means unreadable output."""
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
        running = [target for target, runs in on.items() if runs]
        list(pool.map(functools.partial(simctl, "spawn", udid, "launchctl", "bootout"), running))


def main(arguments):
    p = argparse.ArgumentParser(prog="ios-slim slim",
                                description="Turns off what tests don't need in one simulator. It stays off across restarts.")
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
    if on is None:
        print(f"simulator: {len(off)} services should be off; how many are, can't be read")
        return
    names = sorted({target.rpartition("/")[2] for target in on})
    print(f"simulator: {len(off) - len(names)} of {len(off)} services off" + (f"; still on: {', '.join(names)}" if names else ""))
