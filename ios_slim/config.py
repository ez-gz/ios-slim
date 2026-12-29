"""Two small JSON files, both optional.

~/.cache/ios-slim/config.json (IOS_SLIM_HOME moves the folder): this Mac.
.ios-slim.json in a project: how to build and test it. Without one, `ios-slim test` works out what it can and says what it can't.
Never trust one found above the caller's folder unless the caller owns it: its commands are run.
"""
import contextlib, errno, glob, hashlib, json, os, shlex, stat, subprocess

from . import xclog
from .machine import HOME, sysctl_int

SCRATCH = f"/tmp/ios-slim-{os.getuid()}"
FILE = ".ios-slim.json"
ISSUES = "https://github.com/ez-gz/ios-slim/issues"

QUIET = 60    # seconds without a word after which a run says how far it is: a caller may take silence for a hang

MAC = {
    "lanes": None,          # how many simulators are set up at most (None: by cores and memory); how many are busy is up to the Mac
    "device": None,         # "iPhone 17"; None: the newest iPhone without a second name. With the newest iOS that has it
    "name": "ios-slim",      # its simulators are called "ios-slim 1", ...
    "devices": [],          # ids of simulators to use instead of making its own
    "idle": 8, "free": 20,  # percent of CPU idle and memory free it takes to open one more
    "off": 1800,            # seconds without a run after which its simulators are shut down; 0: they stay on
}
PROJECT = {
    "project": None, "workspace": None, "scheme": None,
    "plan": None,           # which test plan, if the scheme has several
    "lanes": None,          # at most this many simulators for a run of this project: 1 if its tests share one backend
    "skip": [],             # tests that run only when they are named, e.g. "AppUITests/ScreenshotTests"
    "prepare": None,        # a command that makes the Xcode project, e.g. "xcodegen generate"
    "ignore": ["*.md"],     # changes to these don't mean a build
    "build": [],            # more arguments for xcodebuild build-for-testing
    "lane": {},             # {"up": command, "down": command, "idle": seconds}
    "keep": [],             # services or groups of them to leave on (`ios-slim slim --list`)
    "animations": "on",     # "off": UIKit's animations are off in the app under test
    "without": [],          # waits, taps, scroll, session, speed, slim; all leaves out the libraries
    "silence": 30,          # silent seconds before a UI test stalls; two thirds while waiting for idle. Raise on a slow Mac
    "allowance": 180,       # seconds a test may take that doesn't set its own `executionTimeAllowance`
    "timeout": 2100,        # seconds all the tests may take
    # rarely needed
    "share": "classes",     # "tests": a simulator with no class left helps with one still going, from its last test
    "request": None,        # a command that answers what a test asks of the Mac (kit/SlimHost.swift)
    "compileCache": False,  # share compiled files between checkouts of the project
}


def explain(error):
    if isinstance(error, RuntimeError) or (isinstance(error, SystemExit) and isinstance(error.code, str)):
        return str(error).removeprefix("ios-slim: ")
    if isinstance(error, FileNotFoundError) and error.filename in ("xcodebuild", "xcrun"):
        return f"can't find {error.filename}. Check PATH and DEVELOPER_DIR, then run `ios-slim doctor`"
    if isinstance(error, OSError) and error.errno in (errno.EACCES, errno.EROFS) and error.filename:
        path = os.path.abspath(error.filename)
        if HOME.startswith(path + "/") or path == HOME or path.startswith(HOME + "/"):
            return f"can't write {path}. Run as a user with a writable home directory and check permissions on {HOME}"
        if error.errno == errno.EROFS:
            return f"{path} is read-only. Run in a writable checkout"
    if isinstance(error, PermissionError) or (isinstance(error, OSError) and "Operation not permitted" in str(error)):
        return (f"can't write {error.filename or HOME}: this shell is sandboxed. Run the same command outside the sandbox "
                "(ask the user if you must).\nDon't set IOS_SLIM_HOME to get around this: a second queue would use "
                "simulators that others are testing on.")
    if isinstance(error, subprocess.CalledProcessError):
        command = error.cmd if isinstance(error.cmd, str) else shlex.join(map(str, error.cmd))
        text = error.stderr or ""
        if isinstance(text, bytes):
            text = text.decode(errors="replace")
        return (f'`{command}` failed: {text.strip()[-300:] or error.returncode}. If it says "CoreSimulatorService", '
                'this shell is sandboxed: run ios-slim outside the sandbox.')


def _private(path):
    """The folder, made if need be, for this user alone. In /tmp somebody else may have been first, with a link or one of theirs."""
    with contextlib.suppress(FileExistsError):
        os.makedirs(path, mode=0o700, exist_ok=True)
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise RuntimeError(f"{path} is a link, a file or another user's folder, so ios-slim can't use it. Ask the user to remove it")
    if stat.S_IMODE(info.st_mode) != 0o700:
        os.chmod(path, 0o700)
    return path


def ensure_home():
    if os.environ.get("HOME") == "" and not os.environ.get("IOS_SLIM_HOME"):
        raise RuntimeError("HOME is empty. Set HOME to the user's writable home directory")
    return _private(HOME)


def scratch(udid=""):
    """Where we and a simulator's processes, which have our uid, leave each other files (inject/Shared.swift)."""
    path = os.path.join(_private(SCRATCH), udid)
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def _over(defaults, path):
    with contextlib.suppress(FileNotFoundError):
        with open(path) as f:
            try:
                given = json.load(f)
            except ValueError as error:
                raise SystemExit(f"ios-slim: {path} is not JSON: {error}")
        if not isinstance(given, dict):
            raise SystemExit(f"ios-slim: {path} should be a JSON object")
        for key, value in given.items():
            if not key.startswith("_"):
                if key not in defaults:
                    raise SystemExit(f'ios-slim: {path} has no setting "{key}". The settings are: {", ".join(defaults)}. '
                                     f'Explained in {os.path.abspath(__file__)}')
                _check(path, key, value, defaults[key])
        return {**defaults, **given}
    return dict(defaults)


def _check(path, key, value, default):
    kind = str if default is None else type(default)
    if key == "lanes":
        kind = int
    words = {int: "a number, 0 or more", str: "text", bool: "true or false", list: "a list of texts", dict: "an object"}
    fine = (value is None and default is None) or type(value) is kind
    if fine and kind is int and value is not None:
        fine = value >= 0
    if fine and kind is list:
        fine = all(isinstance(v, str) for v in value)
    if fine and key == "build":
        for flag in ("-test-iterations", "-run-tests-until-failure", "-retry-tests-on-failure", "-test-repetition-relaunch-enabled"):
            if flag in value:
                raise SystemExit(f'ios-slim: remove {flag} from "build" in {path}. Use `ios-slim test --repeat N` for fixed rounds '
                                 'or `xcodebuild test` for other repetition modes')
    if fine and key == "name":
        fine, words[str] = value.startswith("ios-slim"), 'a name starting with "ios-slim"'
    if fine and key == "lane":
        kinds = {"up": str, "down": str, "idle": int}
        fine = all(type(v) is kinds.get(k) for k, v in value.items()) and value.get("idle", 0) >= 0
        words[dict] = 'an object with "up" and "down", which are commands, and "idle", a number of seconds'
    if fine and key == "animations":
        fine, words[str] = value in ("on", "off"), '"on" or "off"'
    if fine and key == "share":
        fine, words[str] = value in ("classes", "tests"), '"classes" or "tests"'
    if not fine:
        raise SystemExit(f'ios-slim: "{key}" in {path} should be {words[kind]}')


def mac():
    c = _over(MAC, HOME + "/config.json")
    if len(set(c["devices"])) < len(c["devices"]):
        raise SystemExit(f'ios-slim: "devices" in {HOME}/config.json names a simulator twice')
    if c["devices"]:
        c["lanes"] = len(c["devices"])
    if not c["lanes"]:
        cores, memory = sysctl_int("hw.perflevel0.physicalcpu") or 4, sysctl_int("hw.memsize") or 8 << 30
        c["lanes"] = max(1, min(cores // 2, memory // (6 << 30)))
    return c


def session():
    """Whose simulators these are, for fairness: an agent's session if it says so, else the folder."""
    for name in ("IOS_SLIM_SESSION", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"):
        if os.environ.get(name):
            return os.environ[name]
    return os.getcwd()


def list_dir(folder):
    with contextlib.suppress(OSError):
        return os.listdir(folder)
    return []


def read_cache(path, default):
    with contextlib.suppress(OSError, ValueError), open(path) as f:
        return json.load(f)
    return default


def git(root, *args):
    try:
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    except FileNotFoundError:
        return subprocess.CompletedProcess(args, 1, "")


def project_key(root):
    """The same for every checkout of a project, so a new one knows how long its tests take."""
    out = git(root, "rev-parse", "--git-common-dir", "--show-prefix")
    common, _, prefix = out.stdout.partition("\n")
    at = os.path.realpath(os.path.join(root, common)) + "/" + prefix.strip() if out.returncode == 0 else os.path.realpath(root)
    return hashlib.sha256(at.encode()).hexdigest()[:12]


def project():
    """(the project's folder, its settings)"""
    ensure_home()   # the libraries can build before the first call to the queue
    folder = here = os.getcwd()
    while True:
        path = os.path.join(folder, FILE)
        # Its commands are run, and further up, in /tmp say, anybody can have put one.
        if os.path.exists(path) and (folder == here or os.stat(path).st_uid == os.getuid()):
            return folder, _over(PROJECT, path)
        if os.path.exists(os.path.join(folder, ".git")) or os.path.dirname(folder) == folder:
            return here, dict(PROJECT)
        folder = os.path.dirname(folder)


def deeper(root):
    """Hints only. Without git don't walk a whole tree of dependencies."""
    out = git(root, "ls-files", "-co", "--exclude-standard", "-z", "--", "*.xcodeproj/*", "*.xcworkspace/*")
    files = out.stdout.split("\0")
    if out.returncode:
        files = (os.path.relpath(p, root) for depth in (2, 3)
                 for p in glob.iglob(os.path.join(glob.escape(root), "*/" * depth + "*.xc*")))
    folders = set()
    for path in files:
        parts = path.split("/")
        for i, part in enumerate(parts):
            if part in ("Pods", "Pods.xcodeproj"):
                break
            if part.endswith((".xcodeproj", ".xcworkspace")):
                if i > 1:
                    folders.add("/".join(parts[:i]))
                break   # not the workspace inside a project
    return sorted(folders)


def schemes(root, which, build=()):
    flags = [arg for arg in build if arg in ("-skipMacroValidation", "-skipPackagePluginValidation")]
    out = subprocess.run(["xcodebuild", "-list", "-json", *which, *flags], cwd=root, capture_output=True, text=True)
    try:
        if not out.returncode:
            listed = json.loads(out.stdout[out.stdout.index("{"):])
            return (listed.get("workspace") or listed.get("project") or {}).get("schemes", [])
    except ValueError:
        pass
    reason = (out.stdout + "\n" + out.stderr).strip()[-400:]
    hint = xclog.hint(reason) or "Check the project in Xcode."
    raise SystemExit(f'ios-slim: xcodebuild -list failed. {hint} To skip listing, set "scheme" in {FILE}: {reason}')


def project_candidates(root):
    folders = (entry for entry in os.scandir(root) if entry.is_dir() and entry.name != "Pods")
    below = [e.path for e in folders if not e.name.startswith(".") and not e.name.endswith((".xcodeproj", ".xcworkspace"))]
    found = []
    for folder in [root] + sorted(below):
        names = sorted(n for n in os.listdir(folder) if n.endswith((".xcworkspace", ".xcodeproj")) and n != "Pods.xcodeproj")
        workspaces = [n for n in names if n.endswith(".xcworkspace")]
        found.extend(os.path.join(folder, n) for n in (workspaces or names))
        if found and os.path.dirname(found[0]) == root:
            break   # prefer the root's own project
    return found


def find_xcode(root, c):
    """Fills in the project and the scheme when there is only one it can be."""
    file = os.path.join(root, FILE)
    action = "Add to" if os.path.exists(file) else "Write"

    def suggest(key, value="ONE OF THESE"):
        return f"{action} {file}: " + json.dumps({key: value})

    if not c["project"] and not c["workspace"]:
        found = project_candidates(root)
        if not found:
            missing = f"ios-slim: no .xcodeproj or .xcworkspace in {root} or one level below. "
            folders = deeper(root)
            if folders:
                if os.path.exists(file):
                    raise SystemExit(missing + f'Found in {", ".join(folders)}. Set "project" or "workspace" to its path in {file}')
                raise SystemExit(missing + "Run `ios-slim test` in: " + ", ".join(folders))
            hint = "If a tool makes the project, set its command. " + suggest("prepare", "tuist generate --no-open")
            if os.path.isfile(os.path.join(root, "Package.swift")):
                raise SystemExit("ios-slim: `ios-slim test` needs an Xcode project. For a package, run "
                                 """`ios-slim run -- sh -c 'xcodebuild test -scheme NAME -destination "id=$SIM_UDID"'`. """ + hint)
            raise SystemExit(missing + "Run `ios-slim test` in the project folder. " + hint)
        paths = [os.path.relpath(f, root) for f in found]
        keys = {"workspace" if p.endswith(".xcworkspace") else "project" for p in paths}
        if len(paths) > 1:
            options = " or ".join(suggest(key) for key in sorted(keys))
            raise SystemExit(f'ios-slim: more than one Xcode project: {", ".join(paths)}. {options}')
        c[keys.pop()] = paths[0]
    which = ["-workspace", c["workspace"]] if c["workspace"] else ["-project", c["project"]]
    if not c["scheme"]:
        choices = schemes(root, which, c["build"])
        name = os.path.splitext(os.path.basename(which[1]))[0]
        if len(choices) > 1 and name in choices:
            choices = [name]
        elif len(choices) > 1:
            pods = os.path.join(root, os.path.dirname(which[1]), "Pods", "Target Support Files")
            dependencies = ("-Package", " (Package)")
            candidates = (s for s in choices if s != "Pods" and not s.startswith("Pods-") and not s.endswith(dependencies))
            choices = [s for s in candidates if not os.path.isdir(os.path.join(pods, s))] or choices
        if not choices:
            raise SystemExit("ios-slim: no schemes. Share a scheme in Xcode and run `ios-slim test` again")
        if len(choices) != 1:
            raise SystemExit(f'ios-slim: which scheme? {", ".join(choices)}. ' + suggest("scheme"))
        c["scheme"] = choices[0]
    return which
