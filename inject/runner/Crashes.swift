import XCTest

/// Xcode tells every test runner on the Mac of a crash, by the name and id of the process. XCTest then fails the test that is running,
/// "Critical process Demo crashed in (null)", though its own app is fine: the crash was on another simulator, in another agent's run of
/// the same app or in this one's next lane. The crash report would say where, but it is written seconds after the test has failed, or not
/// at all. But all that runs on a simulator is started by its own `launchd_sim`, this runner too. So a crash of a process with another
/// parent is ignored. With any other XCTest goes on as always, also with one that was gone before we saw its parent.
enum Crashes {
    private typealias Handle = @convention(c) (AnyObject, Selector, NSObject) -> Void

    static func ignoreOtherSimulators() {
        let name = "crashedProcessInfo:", selector = NSSelectorFromString(name)
        guard let method = Shared.method(NSClassFromString("XCUIApplicationMonitor"), name, "v24@0:8@16") else { return }
        guard let parents = Parents() else { return unfit("proc_listallpids") }
        let original = unsafeBitCast(method_getImplementation(method), to: Handle.self), here = getppid()
        let handle: @convention(block) (AnyObject, NSObject) -> Void = { monitor, crash in
            if crash.responds(to: NSSelectorFromString("pid")), let pid = crash.value(forKey: "pid") as? Int32,
               let parent = parents.of(pid), parent != here {
                return print("ios-slim: process \(pid) crashed on another simulator: not this test's")
            }
            original(monitor, selector, crash)
        }
        method_setImplementation(method, imp_implementationWithBlock(handle))
    }
}

/// The parent of each process on the Mac, looked up four times a second, because a crash is told after the process is gone.
private final class Parents: @unchecked Sendable {
    private typealias List = @convention(c) (UnsafeMutableRawPointer?, Int32) -> Int32
    private typealias Info = @convention(c) (Int32, Int32, UInt64, UnsafeMutableRawPointer, Int32) -> Int32
    private let list: List, info: Info, lock = NSLock()
    private var parents: [Int32: Int32] = [:], gone: [Int32: Date] = [:], living = Set<Int32>()
    private var pids = [Int32](repeating: 0, count: 8192), facts = [UInt32](repeating: 0, count: 34)   // struct proc_bsdinfo

    init?() {
        let here = UnsafeMutableRawPointer(bitPattern: -2)   // RTLD_DEFAULT
        guard let list = dlsym(here, "proc_listallpids"), let info = dlsym(here, "proc_pidinfo") else { return nil }
        (self.list, self.info) = (unsafeBitCast(list, to: List.self), unsafeBitCast(info, to: Info.self))
        Thread.detachNewThread { while true { self.look(); usleep(250_000) } }
    }

    func of(_ pid: Int32) -> Int32? { lock.withLock { parents[pid] } }

    private func look() {
        let count = Int(list(&pids, Int32(pids.count * 4))), before = living
        living = Set(pids.prefix(max(count, 0)))
        lock.withLock {
            for pid in before.subtracting(living) { gone[pid] = Date() }
            for pid in living.subtracting(before) {   // an id can come round again
                let known = info(pid, 3, 0, &facts, 136) == 136   // PROC_PIDTBSDINFO
                (parents[pid], gone[pid]) = (known ? Int32(bitPattern: facts[4]) : nil, nil)   // pbi_ppid
            }
            for (pid, since) in gone where since.timeIntervalSinceNow < -60 { (parents[pid], gone[pid]) = (nil, nil) }
        }
    }
}
