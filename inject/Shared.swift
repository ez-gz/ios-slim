import Foundation

/// What the app and the test runner say to each other goes through small files here. A simulator's processes see the Mac's
/// own /tmp, and every one of them knows its simulator's id, so each simulator has a folder and nothing is configured.
/// `ios-slim test` has made it (`scratch` in ios_slim/config.py), for this user alone; a simulator's processes have the user's uid.
/// (This file is compiled into both libraries.)
enum Shared {
    static let environment = ProcessInfo.processInfo.environment
    static let device = getenv("SIMULATOR_UDID").map { String(cString: $0) } ?? "unknown"
    static let folder = "/tmp/ios-slim-\(getuid())/\(device)"

    /// The parts to leave out, to rule one out when a test misbehaves. `ios-slim test --without` has fewer and larger ones
    /// (`PARTS` in ios_slim/xctestrun.py says which of these each stands for).
    private static let without = Set((environment["IOS_SLIM_WITHOUT"] ?? "").split(separator: ",").map(String.init))
    static func has(_ part: String) -> Bool { !without.contains(part) }

    static func read(_ name: String) -> String? { try? String(contentsOfFile: folder + "/" + name, encoding: .utf8) }
    @discardableResult static func write(_ text: String, to name: String) -> Bool {
        (try? text.write(toFile: folder + "/" + name, atomically: true, encoding: .utf8)) != nil
    }
    /// The app says which processes are this simulator's own: Xcode also tells the runner of crashes on others.
    static func noteProcess() {
        let file = open(folder + "/processes", O_WRONLY | O_CREAT | O_APPEND, 0o644), line = "\(getpid())\n"
        guard file >= 0 else { return }
        Darwin.write(file, line, line.utf8.count)
        close(file)
    }
    static func notification(_ name: String) -> String { "ios-slim.\(device).\(name)" }

    /// A number both processes have in memory: how often the app has laid something out.
    static func changes(writable: Bool) -> UnsafeMutablePointer<UInt64>? {
        let file = open(folder + "/changes", O_RDWR | O_CREAT, 0o644)
        guard file >= 0 else { return nil }
        defer { close(file) }
        let access = writable ? PROT_READ | PROT_WRITE : PROT_READ
        guard ftruncate(file, 8) == 0, let at = mmap(nil, 8, access, MAP_SHARED, file, 0), at != MAP_FAILED else { return nil }
        return at.assumingMemoryBound(to: UInt64.self)
    }

    /// The method, if it still takes and returns what it did when this was written. Called any other way it would crash, so
    /// after an Xcode or iOS that changed one, that part is left out and says so. What is there may already be the app's own
    /// replacement, or an SDK's: call the implementation you found, and both run.
    /// `encoding` is Objective-C's: the result, then each argument, each with a number for its size or place. "v24@0:8@16" gives
    /// nothing back (v) and takes the object (@), the selector (:) and one more object. B is a Bool, q an Int, d a Double, @? a block.
    static func method(_ type: AnyClass?, _ name: String, _ encoding: String) -> Method? {
        guard let type, let method = class_getInstanceMethod(type, NSSelectorFromString(name)) else { unfit(name); return nil }
        let now = method_getTypeEncoding(method).map { String(cString: $0) } ?? "?"
        guard now == encoding else { unfit("\(name) (\(now), not \(encoding))"); return nil }
        return method
    }
}

/// Says that a part was left out: in the log, and in a file that `ios-slim test` reads for its report, because the app's output
/// isn't in the log. The speed library, in C, calls it from a constructor, before `main`: so nothing but libc and strings here.
@_cdecl("slim_unfit")
public func unfit(_ what: UnsafePointer<CChar>) {
    let name = String(cString: what), line = name + "\n"
    fputs("ios-slim: no " + name + " here; going on without that part\n", stdout)
    let file = open(Shared.folder + "/unfit", O_WRONLY | O_CREAT | O_APPEND, 0o644)
    guard file >= 0 else { return }
    write(file, line, line.utf8.count)
    close(file)
}
