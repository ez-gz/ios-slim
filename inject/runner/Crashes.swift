import XCTest

/// Xcode tells every test runner on the Mac of a crash, by the name and id of the process. XCTest then fails the test that is running,
/// "Critical process Demo crashed in (null)", though its own app is fine: the crash was on another simulator, in another agent's run of
/// the same app or in this one's next lane. The crash report would say where, but it is written seconds after the test has failed, or not
/// at all. So each app that has ios-slim's library notes its id as it starts, and what isn't noted was somewhere else. An app that iOS
/// opened by itself, for a link say, has no library: for those this looks where every app process runs. XCTest goes on as always with a
/// crash on this simulator, and with any if no app has noted itself.
enum Crashes {
    private typealias Handle = @convention(c) (AnyObject, Selector, NSObject) -> Void

    static func ignoreOtherSimulators() {
        let name = "crashedProcessInfo:", selector = NSSelectorFromString(name)
        guard let method = Shared.method(NSClassFromString("XCUIApplicationMonitor"), name, "v24@0:8@16") else { return }
        guard let apps = Apps() else { return unfit("proc_listallpids") }
        try? FileManager.default.removeItem(atPath: Shared.folder + "/processes")
        let original = unsafeBitCast(method_getImplementation(method), to: Handle.self)
        let handle: @convention(block) (AnyObject, NSObject) -> Void = { monitor, crash in
            if crash.responds(to: NSSelectorFromString("pid")), let pid = crash.value(forKey: "pid") as? Int32,
               let noted = Shared.read("processes")?.split(separator: "\n"), !noted.contains("\(pid)") {
                let place = apps.simulator(of: pid)
                if place != Shared.device {
                    return print("ios-slim: process \(pid) crashed on another simulator, \(place ?? "not seen here"): not this test's")
                }
            }
            original(monitor, selector, crash)
        }
        method_setImplementation(method, imp_implementationWithBlock(handle))
    }
}

/// Which app process runs on which simulator, looked up four times a second. A process is asked for its path until it isn't iOS's
/// launcher any more, which becomes the app: on a very busy Mac we saw that take 36 s.
private final class Apps: @unchecked Sendable {
    private typealias List = @convention(c) (UnsafeMutableRawPointer?, Int32) -> Int32
    private typealias Path = @convention(c) (Int32, UnsafeMutableRawPointer, UInt32) -> Int32
    private let list: List, path: Path, lock = NSLock()
    private var known = Set<Int32>(), simulators: [Int32: String] = [:], gone: [Int32: Date] = [:]
    private var pids = [Int32](repeating: 0, count: 8192), text = [CChar](repeating: 0, count: 4096)

    init?() {
        let here = UnsafeMutableRawPointer(bitPattern: -2)   // RTLD_DEFAULT
        guard let list = dlsym(here, "proc_listallpids"), let path = dlsym(here, "proc_pidpath") else { return nil }
        (self.list, self.path) = (unsafeBitCast(list, to: List.self), unsafeBitCast(path, to: Path.self))
        Thread.detachNewThread { while true { self.look(); usleep(250_000) } }
    }

    func simulator(of pid: Int32) -> String? { lock.withLock { simulators[pid] } }

    private func look() {
        let count = Int(list(&pids, Int32(pids.count * 4))), living = Set(pids.prefix(max(count, 0)))
        known.formIntersection(living)   // an id can come round again
        for pid in living where !known.contains(pid) && path(pid, &text, UInt32(text.count)) > 0 {
            let found = String(cString: text), folder = found.range(of: "Devices/")   // CoreSimulator/Devices or XCTestDevices
            if !found.hasSuffix("/xpcproxy_sim") { known.insert(pid) }
            let place = folder.map { String(found[$0.upperBound...].prefix(36)) }.flatMap { UUID(uuidString: $0) == nil ? nil : $0 }
            lock.withLock { simulators[pid] = place }
        }
        lock.withLock {   // a crash is told after the process is gone
            for pid in simulators.keys { gone[pid] = living.contains(pid) ? nil : gone[pid] ?? Date() }
            for (pid, since) in gone where since.timeIntervalSinceNow < -60 { (simulators[pid], gone[pid]) = (nil, nil) }
        }
    }
}
