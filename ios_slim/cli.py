"""Dispatch bin/ios-slim commands and diagnose this Mac.
Leave the test verdict to runner.py so nothing prints after it."""
import argparse, difflib, json, os, platform, shutil, signal, subprocess, sys, tempfile, time

from . import __version__, build, child, config, install, lane, machine, queue, runner, slim

COMMANDS = {
    "test [TEST...]": "build if needed, then test",
    "run -- COMMAND": """one booted simulator: ios-slim run -- sh -c 'CMD "$SIM_UDID"'""",
    "turn NAME -- COMMAND": "one at a time on this Mac",
    "slim [UDID]": "turn off services tests don't need; --undo, --list",
    "off": "shut down the simulators nobody is using",
    "doctor": "check this Mac, its load and recent stops",
    "install": "link the command, copy the skill and run doctor",
    "uninstall": "remove ios-slim's simulators, files, skill and link",
    "watch": "the queue live, or once without a terminal",
}


def say(text):
    print("ios-slim: " + text, file=sys.stderr, flush=True)


def run(command):
    _, settings = config.project()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    job = queue.join(os.getpid(), 1, " ".join(command)[:60])
    try:
        n, udid = queue.wait(job, say=say)
        try:
            lane.boot(udid, settings, say)
        except BaseException:
            queue.give(job, n, broken=True)
            raise
        queue.ready(job, n)
        code, _ = child.run(command, env={**os.environ, "SIM_UDID": udid, "IOS_SLIM_LANE": n})
    finally:
        queue.done(job, say=say)
    return code


def doctor(installing=False):
    fine = True

    def check(ok, what, fix):
        nonlocal fine
        if not ok:
            fine = False
        print(("ok    " if ok else "WRONG ") + what + ("" if ok else f"\n      {fix}"))
        return ok

    # Asked of the kernel: a terminal under Rosetta says x86_64 on any Mac.
    if not check(platform.system() == "Darwin" and machine.sysctl_int("hw.optional.arm64"), "a Mac with Apple silicon",
                 "ios-slim doesn't support Intel Macs or other systems; use `xcodebuild test` here"):
        return 1

    def writable(folder, ensure):
        try:
            with tempfile.TemporaryFile(dir=ensure()):
                pass
        except RuntimeError as error:
            return check(False, str(error), f"ask the user to check the owner and permissions of {folder}")
        except OSError as error:
            return check(False, f"can't write {folder}", config.explain(error) or f"check permissions: {error}")
        return check(True, f"can write {folder}", "")

    home = writable(config.HOME, config.ensure_home)
    writable(config.SCRATCH, config.scratch)
    try:
        c = config.mac() if home else config.MAC
    except (SystemExit, OSError) as error:
        check(False, f"can't use {config.HOME}/config.json", config.explain(error) or str(error))
        return 1
    check_xcode(c, home, check)
    if not installing:
        blocked = list(install.conflicts())
        for path in blocked:
            print("      " + install.move(path))
        if not blocked and not install.current():
            print("      the skill for agents is missing or old: ios-slim install")
    check_load(c, home, check)
    return 0 if fine else 1


def check_load(c, home, check):
    r = machine.reading()
    stuck = machine.frozen(r)
    danger = stuck or machine.trouble(r)
    check(not danger, machine.line(r), (danger or "") + ("." if stuck else '. Wait until "ios-slim doctor" exits 0.'))
    if home:
        with queue.locked() as (state, _):
            why = queue.cannot_open(state, c) or machine.no_room(r, c["idle"], c["free"])
        print("      the queue would " + (f"not open another simulator now: {why}" if why else "open another simulator now"))
        stops = machine.stopped()
        print("      runs stopped to protect the Mac:" + ("" if stops else " none"))
        for line in stops:
            print("      " + line)


def check_xcode(c, home, check):
    try:
        xcode = subprocess.run(["xcodebuild", "-version"], capture_output=True, text=True)
        version = " ".join(xcode.stdout.split()) if not xcode.returncode else ""
    except FileNotFoundError:
        version = ""
    if check(version, version or "Xcode", "install Xcode, then ask the user to run: sudo xcode-select -s /Applications/Xcode.app"):
        try:
            listed = json.loads(queue.simctl("list", "-j").stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            check(False, "can't list simulators", config.explain(error) or "open Xcode and run `xcrun simctl list`")
        else:
            devices = [d for group in listed.get("devices", {}).values() for d in group]
            if c["devices"]:
                ios = {r["identifier"]: r["name"] for r in listed.get("runtimes", [])
                       if r["isAvailable"] and ".iOS-" in r["identifier"]}
                available = {}
                for key, group in listed["devices"].items():
                    if key not in ios:
                        continue
                    for device in group:
                        if device.get("isAvailable", True):
                            available[device["udid"]] = f"{device['name']} on {ios[key]}"
                missing = [u for u in c["devices"] if u not in available]
                check(not missing, ", ".join(available.get(u, f"missing {u}") for u in c["devices"]),
                      f'check "devices" in {config.HOME}/config.json against `xcrun simctl list devices available`')
            else:
                device, runtime = queue.kind_of_simulator(listed, c["device"])
                check(runtime, f"{device} on {runtime['name'] if runtime else 'no installed iOS'}",
                      f'run `xcodebuild -downloadPlatform iOS`, or change "device" in {config.HOME}/config.json')
            others = [d["name"] for d in devices if d["state"] == "Booted" and not queue.named(d, c) and d["udid"] not in c["devices"]]
            print(f"      {len(others)} other booted simulators" + (": " + ", ".join(others) if others else ""))
        if home:
            if build.libraries(lambda text: print("      " + text)):
                print("ok    the libraries build with this Xcode")
            else:
                print("WARN  without them tests only run at Xcode's speed. Please report the errors above: " + config.ISSUES)


def show_queue(argv):
    commands = "\n".join(f"  {usage:22} {text}" for usage, text in COMMANDS.items())
    p = argparse.ArgumentParser(prog="ios-slim", formatter_class=argparse.RawDescriptionHelpFormatter,
                                usage="ios-slim [--json] | ios-slim COMMAND [--help]",
                                description="With no command: who has which simulator, and who is next.\n\n" + commands,
                                epilog=f"Docs: {install.ROOT}/docs\nSettings: {os.path.abspath(config.__file__)}",
                                allow_abbrev=False)
    p.add_argument("--json", action="store_true", help="show the queue as data")
    p.add_argument("--version", action="version", version=__version__, help="show the version")
    if p.parse_args(argv).json:
        with queue.locked() as (state, _):
            pass
        print(json.dumps(state, indent=1))
    else:
        print(queue.view())
    return 0


def run_command(p, args, turn):
    if turn:
        p.add_argument("name", metavar="NAME", help="commands with the same name take turns")
    p.add_argument("command", metavar="COMMAND", nargs=argparse.REMAINDER, help="the command and its arguments, after --")
    a = p.parse_args(args)
    at = 1 if turn else 0
    if args[at:at + 1] != ["--"] or not args[at + 1:]:
        tool = args[1] if len(args) > 1 and args[1] != "--" else "COMMAND"
        example = f"turn {a.name} -- {tool}" if turn else "run -- COMMAND"
        raise queue.Refused(f'the command goes after "--": ios-slim {example}')
    command = args[at + 1:]
    if not shutil.which(command[0]):
        raise queue.Refused(f"can't run {command[0]}: not found or not executable")
    return queue.turn(a.name, command, say=say) if turn else run(command)


def dispatch(argv):
    before = argv[:argv.index("--")] if "--" in argv else argv
    if "--json" in before and any(not word.startswith("-") for word in argv):
        message = "--json shows the queue. A test run's data is in .ios-slim/runs/<run>/result.json"
        if argv[0] == "test":
            print(f"ios-slim: {message}\nRESULT: not run (--json is only for the queue)")
            return 2
        raise queue.Refused(message)
    if not argv or argv[0].startswith("-"):
        return show_queue(argv)

    name, args = argv[0], argv[1:]
    commands = {usage.split()[0]: (usage, text) for usage, text in COMMANDS.items()}
    if name not in commands:
        nearest = difflib.get_close_matches(name, commands, n=1)
        hint = f'Did you mean "ios-slim {nearest[0]}"?' if nearest else "`ios-slim` alone shows the queue, `ios-slim --help` the commands"
        raise queue.Refused(f'no command "{name}". {hint}')
    if name == "test":
        return runner.main(args)
    if name == "slim":
        return slim.main(args)
    usage, text = commands[name]
    p = argparse.ArgumentParser(prog=f"ios-slim {name}", usage=f"ios-slim {usage}", description=text, allow_abbrev=False)
    if name in ("turn", "run"):
        return run_command(p, args, turn=name == "turn")
    if name == "off":
        p.add_argument("--later", action="store_true", help=argparse.SUPPRESS)
        if p.parse_args(args).later:
            print(queue.off_now())
        else:
            queue.off()
        return 0
    p.parse_args(args)
    if name == "doctor":
        return doctor()
    if name == "install":
        return install.install(lambda: doctor(installing=True))
    if name == "uninstall":
        return install.uninstall()
    if not sys.stdout.isatty():
        print(queue.view())
        return 0
    while True:
        print("\033[H\033[2J" + queue.view(), flush=True)
        time.sleep(2)


def main():
    try:
        code = dispatch(sys.argv[1:])
    except KeyboardInterrupt:
        sys.exit(130)
    except (Exception, SystemExit) as error:
        text = config.explain(error)
        if text is None:
            raise
        say(text)
        sys.exit(1)
    sys.exit(code)
