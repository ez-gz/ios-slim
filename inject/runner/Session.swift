import notify
import XCTest

/// `launch()` on an app that is running and can start over (`Session` in the app, `kit/SlimReset.swift`) hands it the new
/// arguments instead of ending and starting it: under a second instead of about six. Only a test's first launch: a test that
/// launches a second time, or calls `terminate()` first, is about surviving a real one, and gets it. `--without session` leaves it
/// out.
@MainActor
enum Session {
    private static var commandID = 0
    /// False once this test has launched something.
    static var isFresh = false

    static func install() {
        guard let launch = Shared.method(XCUIApplication.self, "launch", "v16@0:8"),
              Shared.method(XCUIApplication.self, "bundleID", "@16@0:8") != nil,
              let ours = class_getInstanceMethod(XCUIApplication.self, #selector(XCUIApplication.slimLaunch)) else { return }
        try? FileManager.default.removeItem(atPath: Shared.folder + "/session")
        method_exchangeImplementations(launch, ours)
    }

    /// True once the app has started over with `app`'s arguments. False: it has to be launched.
    static func handOver(_ app: XCUIApplication) -> Bool {
        guard isFresh, let listening = Shared.read("session"), !listening.isEmpty else { return false }
        // Another app that happens to be running must not get this one's launch: hence its id.
        guard (app.value(forKey: "bundleID") as? String) == listening else { return false }
        guard app.state == .runningForeground || app.state == .runningBackground else { return false }
        app.activate()
        commandID += 1
        let me = "\(ProcessInfo.processInfo.processIdentifier)-\(commandID)"
        for name in ["launch.ack", "launch.heard"] { try? FileManager.default.removeItem(atPath: Shared.folder + "/" + name) }
        let body: [String: Any] = ["id": me, "bundle": listening, "arguments": app.launchArguments, "environment": app.launchEnvironment]
        guard let data = try? JSONSerialization.data(withJSONObject: body), let text = String(data: data, encoding: .utf8),
              Shared.write(text, to: "launch.json") else { return false }
        notify_post(Shared.notification("launch"))
        // An app that has said it heard gets longer. Both stay under the 20 s after which a silent run counts as stuck.
        let start = Date()
        var heard = false
        while Date().timeIntervalSince(start) < (heard ? 17 : 8) {
            if !heard, Shared.read("launch.heard") == me { heard = true }
            if let answer = Shared.read("launch.ack"), answer.hasPrefix(me) {
                guard answer == me else { break }
                print("ios-slim: the app started over")
                return true
            }
            RunLoop.current.run(until: Date().addingTimeInterval(0.01))
        }
        print("ios-slim: the app didn't start over (\(heard ? "heard" : "not heard")); launching it")
        return false
    }
}

extension XCUIApplication {
    @objc func slimLaunch() {
        let handed = Session.handOver(self)
        Session.isFresh = false
        if handed { return }
        try? FileManager.default.removeItem(atPath: Shared.folder + "/session")
        let own = launchEnvironment
        launchEnvironment["IOS_SLIM_LAUNCHED"] = own.keys.sorted().joined(separator: ",")
        slimLaunch()   // XCTest's own
        launchEnvironment = own
    }
}
