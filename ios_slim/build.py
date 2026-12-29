"""Build the project and the injected libraries for runner.py. Doctor also builds the libraries.
Never reuse a build after its inputs changed or a rebuild failed."""
import contextlib, fnmatch, functools, hashlib, json, os, re, shutil, subprocess, threading, time

from . import child, config, queue, slim, xclog

HERE = os.path.dirname(os.path.abspath(__file__))
INJECT = os.path.join(os.path.dirname(HERE), "inject")
CHECK = 300   # seconds that the check of the speed library may take: ~40 is usual
PROJECT_INPUTS = re.compile(r"(.*/)?(project\.ya?ml|Podfile(\.lock|\.yaml)?|.*\.podspec(\.json)?|"
                            r"(Project|Workspace|Tuist|Plugin|Package)\.swift|(Tuist|ProjectDescriptionHelpers)/.*)")


class BuildFailed(Exception):
    pass


@contextlib.contextmanager
def minutes(what, say):
    """Says each minute that it is still going: a caller may take silence for a hang."""
    start, over = time.time(), threading.Event()

    def tell():
        while not over.wait(config.QUIET):
            say(f"{what}: {queue.ago(time.time() - start)} so far")
    teller = threading.Thread(target=tell, daemon=True)
    teller.start()
    try:
        yield
    finally:
        over.set()
        teller.join()


def files(root, ignore):
    """What a build may read, as seen from `root`: the whole git repository's files, because the code may be beside the project
    ("../../packages/..."). Walk the project too if git ignores it."""
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z", ":/"], cwd=root, capture_output=True, text=True)
    names = [] if out.returncode else out.stdout.split("\0")
    if out.returncode or subprocess.run(["git", "check-ignore", "-q", "."], cwd=root, capture_output=True).returncode == 0:
        for at, dirs, found in os.walk(root):
            dirs[:] = [d for d in dirs if d not in (".git", ".ios-slim", "DerivedData", "build")]
            names += [os.path.relpath(os.path.join(at, f), root) for f in found]
    inputs = {n for n in names if n and "/.ios-slim" not in "/" + n}
    for pattern in ignore:
        inputs.difference_update(fnmatch.filter(names, pattern))
    return sorted(n for n in inputs if os.path.lexists(os.path.join(root, n)))


def fingerprint(root, names, *more):
    seen = hashlib.sha256(repr(more).encode())
    for name in names:
        try:
            s = os.stat(os.path.join(root, name))
            seen.update(f"{name}\0{s.st_mtime_ns}\0{s.st_ctime_ns}\0{s.st_size}\n".encode())   # `cp -p` restores mtime, not ctime
        except OSError:
            pass
    return seen.hexdigest()


def definitions(root, names, prepare):
    """Follow includes from standard project files and those named in `prepare`. Extra matches only cost a rebuild."""
    found, new = [], [n for n in names if PROJECT_INPUTS.fullmatch(n) or os.path.basename(n.rstrip("/")) in prepare]
    while new:
        found.append(new.pop())
        with contextlib.suppress(OSError), open(os.path.join(root, found[-1]), errors="replace") as f:
            text = f.read()
            new += [n for n in names if n.endswith((".yml", ".yaml", ".json")) and os.path.basename(n) in text and n not in found + new]
    return sorted(found)


@functools.lru_cache(None)
def xcode_version():
    return subprocess.run(["xcodebuild", "-version"], capture_output=True, text=True).stdout


def look_for_runtime():
    """Without an iOS to test on, a build is minutes for nothing."""
    settings = config.mac()
    if not settings["devices"]:
        listed = subprocess.run(["xcrun", "simctl", "list", "-j"], capture_output=True, text=True, check=True).stdout
        device, available = queue.kind_of_simulator(json.loads(listed), settings["device"])
        if not available:
            raise SystemExit(f'no iOS simulator runtime here has an {device}. `xcodebuild -downloadPlatform iOS` gets one, '
                             f'or set "device" in {config.HOME}/config.json')


def libraries(say):
    """The two libraries for this Xcode, built the first time."""
    names = []
    for folder, _, files in os.walk(INJECT):
        names.extend(os.path.join(folder, f) for f in files if f.endswith((".swift", ".c", ".m", ".sh")))
    seen = hashlib.sha256(xcode_version().encode())
    for name in sorted(names):
        with open(name, "rb") as f:
            seen.update(f.read())
    folder = os.path.join(config.HOME, "lib", seen.hexdigest()[:16])
    if not os.path.exists(folder + "/libios-slim-runner.dylib"):
        start, building = time.time(), folder + f".{os.getpid()}"
        with minutes("building ios-slim's libraries", say):
            code, out = child.run([INJECT + "/build.sh", building], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if code:
            say("the libraries that make tests faster don't build with this Xcode; going on without them:\n  "
                + "\n  ".join(xclog.build_errors(out)[:5] or out.splitlines()[-5:]))
            shutil.rmtree(building, ignore_errors=True)
            return None
        try:
            os.rename(building, folder)
        except OSError:   # another run was first
            shutil.rmtree(building, ignore_errors=True)
        say(f"libraries: built for this Xcode in {time.time() - start:.0f} s")
    return folder


def prepare_project(root, settings, work, last, names, say):
    prepare = settings["prepare"]
    makes = fingerprint(root, definitions(root, names, prepare), prepare) if prepare else prepare
    gone = "project" in last and not os.path.exists(os.path.join(root, last["project"]))   # git needn't know of one that is made
    if prepare and (gone or (last.get("names"), last.get("makes")) != (names, makes)):
        with open(work + "/prepare.log", "w+", errors="replace") as log:
            with minutes("prepare", say):
                failed = child.shell(prepare, cwd=root, stdout=log, stderr=log)
            if failed:
                log.seek(0)
                say("\n".join(log.read().splitlines()[-15:]))
                raise SystemExit(f"`{prepare}` failed. All of it: {os.path.relpath(log.name)}")
        names = files(root, settings["ignore"])
    return names, makes


def for_testing(root, settings, work, say):
    """Path of the .xctestrun, built again only if something changed."""
    derived, stamp = work + "/build", work + "/built.json"
    names = files(root, settings["ignore"])
    last = {}
    with contextlib.suppress(OSError, ValueError), open(stamp) as f:
        last = json.load(f)
    names, makes = prepare_project(root, settings, work, last, names, say)
    which = config.find_xcode(root, settings)   # in a new checkout `prepare` has only just made it
    current = fingerprint(root, names, os.path.realpath(root), which, settings["scheme"], settings["plan"], settings["prepare"],
                          settings["build"], settings["compileCache"], xcode_version())
    if last.get("fingerprint") == current and os.path.exists(last.get("xctestrun", "")):
        return last["xctestrun"]
    look_for_runtime()
    command = build_command(root, derived, which, settings, say)
    products = derived + "/Build/Products"
    for old in config.list_dir(products):
        if old.endswith(".xctestrun"):
            os.remove(os.path.join(products, old))
    inputs = {"names": names, "makes": makes, "project": which[1]}
    with open(stamp, "w") as f:   # invalidate the old build even if this one fails
        json.dump(inputs, f)
    with minutes("waiting for the build turn", say):
        turn = queue.take_turn("build", say=say)   # two compiles at once take longer than one after the other, and stall the Mac
    start = time.time()
    say(f"building: {os.path.relpath(work)}/build.log has the output")
    try:
        with open(work + "/build.log", "w") as log, minutes("building", say):
            code, _ = child.run(command, cwd=root, stdout=log, stderr=subprocess.STDOUT)
    finally:
        turn.close()
    made = [os.path.join(products, n) for n in config.list_dir(products) if n.endswith(".xctestrun")]
    if code:
        with open(work + "/build.log", errors="replace") as f:
            text = f.read()
        for line in xclog.build_errors(text)[:20] or text.splitlines()[-15:]:
            print(line.replace("/^src", root))   # whole: xcodebuild names the target at the end
        raise BuildFailed(f"(build, {time.time() - start:.0f} s). All of it: {os.path.relpath(work)}/build.log")
    path = select_plan(root, settings, which, made)
    with open(stamp, "w") as f:
        json.dump({**inputs, "fingerprint": current, "xctestrun": path}, f)
    say(f"build: {time.time() - start:.0f} s")
    return path


def select_plan(root, settings, which, made):
    """The one .xctestrun of those just made: there is one for each test plan."""
    if not made:
        others = []
        with contextlib.suppress(SystemExit):
            others = [s for s in config.schemes(root, which) if s != settings["scheme"]]
        hint = f'. The others are {", ".join(others[:20])}' if others else ""
        raise SystemExit(f'the scheme "{settings["scheme"]}" has no tests to run; add a test target to its Test action, '
                         f'or name another scheme in {config.FILE}: {{"scheme": "NAME"}}{hint}')
    made.sort(key=os.path.getmtime)
    if len(made) > 1:
        plans = sorted(os.path.basename(m).split("_iphonesimulator")[0].replace(settings["scheme"] + "_", "", 1) for m in made)
        raise SystemExit(f'the scheme has {len(made)} test plans ({", ".join(plans)}). '
                         f'Say which: --plan NAME, or "plan": "NAME" in {config.FILE}')
    return made[0]


def build_command(root, derived, which, settings, say):
    command = ["xcodebuild", "build-for-testing", *which, "-scheme", settings["scheme"],
               *(["-testPlan", settings["plan"]] if settings["plan"] else []), "-destination", "generic/platform=iOS Simulator",
               "-derivedDataPath", derived, "ARCHS=arm64", "COMPILER_INDEX_STORE_ENABLE=NO", *settings["build"]]
    if settings["compileCache"] and re.search(r"\s", root):
        say("compileCache is off: Xcode can't map a folder whose name has a space in it")
    elif settings["compileCache"]:
        # Map checkout paths to /^src and /^dd for identical builds. Spotlight skips the dot folder, not ~/.cache itself.
        command += ["COMPILATION_CACHE_ENABLE_CACHING=YES", f"COMPILATION_CACHE_CAS_PATH={config.HOME}/.compiled",
                    "COMPILATION_CACHE_LIMIT_SIZE=10G", "CLANG_ENABLE_PREFIX_MAPPING=YES", "SWIFT_ENABLE_PREFIX_MAPPING=YES",
                    "CLANG_ENABLE_PROJECT_PREFIX_MAPPING=YES", "SWIFT_ENABLE_PROJECT_PREFIX_MAPPING=YES",
                    f"SWIFT_OTHER_PREFIX_MAPPINGS={derived}=/^dd", f"CLANG_OTHER_PREFIX_MAPPINGS={derived}=/^dd"]
    return command


def runtime(udid):
    """The simulator runtime name, such as iOS-27-2."""
    for name, devices in json.loads(slim.simctl("list", "devices", "-j").stdout)["devices"].items():
        if any(d["udid"] == udid for d in devices):
            return name.rpartition(".")[2]


def speed_check_result(lib, udid):
    """Does the library agree with Swift on this iOS? None means unchecked: verify after reporting so callers needn't wait."""
    with contextlib.suppress(OSError, ValueError, TypeError), open(lib + "/checked.json") as f:   # stock runs have no lib
        return json.load(f).get(runtime(udid))


def check_speed(lib, udid, say):
    ios = runtime(udid)
    say(f"checking the speed library with {ios}, once, ~40 s; the next run uses it")
    try:
        code, out = child.run([INJECT + "/speed/check.sh"], timeout=CHECK, env={**os.environ, "SIM_UDID": udid},
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except RuntimeError as error:   # as bad as a wrong answer: the next run would wait for it again
        code, out = 1, str(error)
    if code == 3:
        raise RuntimeError(out.strip()[-300:])
    path, known = lib + "/checked.json", {}
    with contextlib.suppress(OSError, ValueError), open(path) as f:
        known = json.load(f)
    with open(path + ".new", "w") as f:
        json.dump({**known, ios: code == 0}, f)
    os.replace(path + ".new", path)
    if code:
        say(f"it failed with {ios} and stays off, until you delete {path}: {out.strip()[-300:]}")
