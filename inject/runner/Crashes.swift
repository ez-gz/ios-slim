import XCTest

/// Xcode tells every test runner on the Mac of a crash, by the name and id of the process. XCTest then fails the test that is running,
/// "Critical process Demo crashed in (null)", though its own app is fine: the crash was on another simulator, in another agent's run of
/// the same app or in this one's next lane. The crash report would say where, but it is written seconds after the test has failed, or not
/// at all. So this notes the processes of other simulators while they live. For any other crash XCTest goes on as always.
enum Crashes {
    private typealias Handle = @convention(c) (AnyObject, Selector, NSObject) -> Void

    static func ignoreOtherSimulators() {
        let name = "crashedProcessInfo:", selector = NSSelectorFromString(name)
        guard let method = Shared.method(NSClassFromString("XCUIApplicationMonitor"), name, "v24@0:8@16") else { return }
        guard let others = OtherSimulators() else { return unfit("proc_listallpids") }
        let original = unsafeBitCast(method_getImplementation(method), to: Handle.self)
        let handle: @convention(block) (AnyObject, NSObject) -> Void = { monitor, crash in
            if crash.responds(to: NSSelectorFromString("pid")), let pid = crash.value(forKey: "pid") as? Int32,
               let other = others.simulator(of: pid) {
                return print("ios-slim: process \(pid) crashed on another simulator, \(other): not this test's")
            }
            original(monitor, selector, crash)
        }
        method_setImplementation(method, imp_implementationWithBlock(handle))
    }
}

/// Which app runs on which other simulator, looked up four times a second. A process is asked for its path only while it is new, for ten
/// seconds: at first it can still be the program that starts it, and on a busy Mac that takes a while.
private final class OtherSimulators: @unchecked Sendable {
    private typealias List = @convention(c) (UnsafeMutableRawPointer?, Int32) -> Int32
    private typealias Path = @convention(c) (Int32, UnsafeMutableRawPointer, UInt32) -> Int32
    private let list: List, path: Path, lock = NSLock()
    private var looks: [Int32: Int] = [:], simulators: [Int32: String] = [:], gone: [Int32: Date] = [:]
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
        let start = looks.isEmpty ? 36 : 0   // what was there before the tests is no longer new
        for pid in living where looks[pid, default: start] < 40 {
            looks[pid, default: start] += 1
            guard path(pid, &text, UInt32(text.count)) > 0 else { continue }
            let found = String(cString: text), folder = found.range(of: "Devices/")   // CoreSimulator/Devices or XCTestDevices
            let other = folder.map { String(found[$0.upperBound...].prefix(36)) }.flatMap { UUID(uuidString: $0) == nil ? nil : $0 }
            lock.withLock { simulators[pid] = other == Shared.device ? nil : other }
        }
        looks = looks.filter { living.contains($0.key) }   // an id can come round again
        lock.withLock {   // a crash is told after the process is gone
            for pid in simulators.keys { gone[pid] = living.contains(pid) ? nil : gone[pid] ?? Date() }
            for (pid, since) in gone where since.timeIntervalSinceNow < -60 { (simulators[pid], gone[pid]) = (nil, nil) }
        }
    }
}
