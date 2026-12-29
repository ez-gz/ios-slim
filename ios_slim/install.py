"""Install a link and the skill, not a second copy of ios-slim.
Never replace someone else's files or remove simulators named by the user."""
import contextlib, fcntl, json, os, re, shutil, signal
from pathlib import Path

from . import config, queue

ROOT = Path(__file__).resolve().parents[1]
COMMAND = ROOT / "bin/ios-slim"
NAME = "ios-simulator-tests"
SKILL = ROOT / "skills" / NAME / "SKILL.md"
GUIDANCE = ("If this Mac has `ios-slim`, run iOS tests with `ios-slim test`, never `xcodebuild test`. "
            "For any other use of a simulator: `ios-slim run -- COMMAND`.")


def skills():
    for folder in (Path.home() / ".agents", Path.home() / ".claude"):
        if folder.name == ".agents" or folder.is_dir():
            yield folder / "skills" / NAME / "SKILL.md"


def ours(path):
    """By its name and what it is about: a skill of your own may have the same name."""
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        return False
    try:
        text = path.read_text()
        lines = text.splitlines()
        if "ios-slim" not in text or not lines or lines[0] != "---" or "---" not in lines[1:]:
            return False
        for line in lines[1:]:
            if line == "---":
                break
            if line.startswith("name:"):
                return line[5:].strip().strip("'\"") == NAME
    except (OSError, UnicodeError):
        pass
    return False


def current():
    try:
        source = SKILL.read_bytes()
        return all(p.read_bytes() == source for p in skills())
    except OSError:
        return False


def conflicts():
    link = Path.home() / ".local/bin/ios-slim"
    found = Path(shutil.which("ios-slim") or link)
    if os.path.lexists(found) and found.resolve() != COMMAND:
        yield found
    for path in skills():
        if path.parent.is_symlink() or path.parent.is_file():
            yield path.parent
        elif os.path.lexists(path) and not ours(path):
            yield path


def move(path):
    return f"not replacing {path}; move it aside and run `{COMMAND} install` again"


def install(doctor):
    if not SKILL.is_file():
        raise RuntimeError(f"missing {SKILL}; run install from a complete checkout")
    link = Path.home() / ".local/bin/ios-slim"
    found = shutil.which("ios-slim")
    broken = not found and link.is_symlink() and not link.exists()
    if broken and link.readlink().name == "ios-slim":
        link.unlink()
    blocked = set(conflicts())
    for path in sorted(blocked):
        print(move(path))
    if not found and link not in blocked and not link.is_symlink():
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(COMMAND)
        print(f"linked {link} to {COMMAND}")

    for path in skills():
        if path in blocked or path.parent in blocked:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SKILL, path)
        print(f"wrote {path}")
    print("For the project's AGENTS.md or CLAUDE.md:\n" + GUIDANCE)
    code = doctor()
    if str(link.parent) not in os.get_exec_path():
        use = link if link.resolve() == COMMAND else COMMAND
        print(f'~/.local/bin is not on PATH; use `{use}` in this shell. Add this line to ~/.zshenv:\nexport PATH="$HOME/.local/bin:$PATH"')
    return code


def removed(path):
    print(f"removed {path}")


def empty(path):
    with contextlib.suppress(OSError):   # leave the folder if anything else is there
        path.rmdir()
        removed(path)


def clean_home(home):
    # config.json belongs to the user. A cache folder may also hold unrelated files.
    for path in home.iterdir():
        if path.is_symlink():
            continue
        if path.is_file() and re.fullmatch(r"state\.json(\.new|\.broken)?|keep\.json(\.\d+)?|hangs\.jsonl|stopped|"
                                           r"lane-\d+-[a-f0-9]{12}\.used(\.down)?", path.name):
            path.unlink()
            removed(path)
        if path.name == ".compiled" and path.is_dir():
            shutil.rmtree(path)
            removed(path)
        if path.name == "times" and path.is_dir():
            for item in path.iterdir():
                if re.fullmatch(r"[a-f0-9]{12}\.json(\.\d+)?", item.name) and item.is_file():
                    item.unlink()
                    removed(item)
            empty(path)
        if path.name == "lib" and path.is_dir():
            for build in path.iterdir():
                if build.is_symlink() or not build.is_dir() or not re.fullmatch(r"[a-f0-9]{16}(\.\d+)?", build.name):
                    continue
                for name in ("libios-slim-app.dylib", "libios-slim-runner.dylib", "checked.json", "checked.json.new"):
                    with contextlib.suppress(FileNotFoundError):
                        (build / name).unlink()
                        removed(build / name)
                empty(build)
            empty(path)


def clean_scratch(ids):
    root = Path(config.SCRATCH)
    if root.is_symlink() or not root.is_dir() or root.stat().st_uid != os.getuid():
        return
    for path in root.iterdir():
        if path.name in ids:   # the others may be in use, by an ios-slim with another IOS_SLIM_HOME
            shutil.rmtree(path)
            removed(path)
    empty(root)


def lock_turns(home, locks):
    """Keep every turn locked until cleanup ends, but remove only files we recognize."""
    turns = []
    for turn in home.glob("turn-*"):
        if turn.is_symlink() or not turn.is_file():
            continue
        f = locks.enter_context(turn.open())
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise queue.Refused(f"{turn.name} is in use; wait for it to finish before uninstalling")
        with contextlib.suppress(ValueError, TypeError):
            if set(json.load(f)) == {"pid", "folder", "start"}:
                turns.append(turn)
    return turns


def uninstall():
    home, link = Path(config.HOME), Path.home() / ".local/bin/ios-slim"
    other_clone = link.is_symlink() and link.resolve() != COMMAND and link.exists()
    if other_clone and not os.environ.get("IOS_SLIM_HOME"):
        raise queue.Refused(f"the ios-slim in use here is another clone; run `{link.resolve()} uninstall`")
    with queue.locked(uninstall=True) as (state, _), contextlib.ExitStack() as locks:
        if state["jobs"]:
            raise queue.Refused("a job is running; wait for it to finish before uninstalling")
        c = config.mac()
        for used in home.glob("lane-*.used"):
            _, _, project = used.read_text().partition(" ")
            if project:
                raise queue.Refused(f"`lane.down` of {project} hasn't run yet, and after uninstalling it never would. Run it there "
                                    f"with IOS_SLIM_LANE={used.name.split('-')[1]}, delete {used}, and uninstall again")
        turns = lock_turns(home, locks)
        timer = state.get("timer")
        if timer and timer["started"] not in (None, "unknown") and queue.started_at(timer["pid"]) == timer["started"]:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(timer["pid"], signal.SIGTERM)   # the shell and its sleep
                print("stopped the off-timer")
        listed = queue.simctl("list", "devices", "-j")
        ids = set(c["devices"])
        for group in json.loads(listed.stdout)["devices"].values():
            for one in group:
                if queue.named(one, c) and one["udid"] not in c["devices"]:
                    queue.delete(one["udid"])
                    ids.add(one["udid"])
                    removed(one["name"])
        clean_scratch(ids)
        for turn in turns:
            turn.unlink()
            removed(turn)
        clean_home(home)
    empty(home)
    if link.is_symlink() and link.resolve() != COMMAND:
        print(f"left {link} and the skill for agents: they belong to {link.resolve()}")
    else:
        for path in skills():
            if ours(path):
                path.unlink()
                removed(path)
                empty(path.parent)
        if link.is_symlink():
            link.unlink()
            removed(link)
    print(f"left the clone at {ROOT}, and .ios-slim and .ios-slim.json in projects")
    if home.exists():
        print(f"left your files in {home}")
    return 0
