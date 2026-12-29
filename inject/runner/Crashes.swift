import XCTest

/// Xcode tells every test runner on the Mac of a crash, by the name of the process alone. XCTest then fails the test that is running,
/// "Critical process Demo crashed in (null)", though its own app is fine: the crash was on another simulator, in another
/// agent's run of the same app or in this one's next lane. The crash report says which simulator it was. Without a report, or if it was
/// this simulator, XCTest goes on as always.
enum Crashes {
    private typealias Handle = @convention(c) (AnyObject, Selector, NSObject) -> Void

    static func ignoreOtherSimulators() {
        let name = "crashedProcessInfo:", selector = NSSelectorFromString(name)
        guard let method = Shared.method(NSClassFromString("XCUIApplicationMonitor"), name, "v24@0:8@16"),
              let home = Shared.environment["SIMULATOR_HOST_HOME"] else { return }
        let original = unsafeBitCast(method_getImplementation(method), to: Handle.self)
        let handle: @convention(block) (AnyObject, NSObject) -> Void = { monitor, crash in
            if crash.responds(to: NSSelectorFromString("pid")), let pid = crash.value(forKey: "pid") as? Int,
               let other = simulator(of: pid, reports: home + "/Library/Logs/DiagnosticReports"), other != Shared.device {
                return print("ios-slim: process \(pid) crashed on another simulator, \(other): not this test's")
            }
            original(monitor, selector, crash)
        }
        method_setImplementation(method, imp_implementationWithBlock(handle))
    }

    /// From a report of the last two minutes: process ids come round again. Both facts are in its first lines.
    private static func simulator(of pid: Int, reports: String) -> String? {
        let folder = URL(fileURLWithPath: reports), now = Date()
        let written = URLResourceKey.contentModificationDateKey
        let files = (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: [written])) ?? []
        for file in files where file.pathExtension == "ips" {
            guard let date = try? file.resourceValues(forKeys: [written]).contentModificationDate,
                  now.timeIntervalSince(date) < 120, let report = try? FileHandle(forReadingFrom: file) else { continue }
            defer { try? report.close() }
            guard let start = try? report.read(upToCount: 8192) else { continue }
            let text = String(decoding: start, as: UTF8.self)
            guard text.contains("\"pid\" : \(pid),"),
                  let path = text.range(of: #"Devices\\?/[0-9A-F-]{36}"#, options: .regularExpression) else { continue }
            return String(text[path].suffix(36))
        }
        return nil
    }
}
