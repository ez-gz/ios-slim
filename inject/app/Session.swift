import notify
import UIKit

/// Hands a running app the next test's launch arguments instead of launching it again. XCTest charges about 6 s a launch,
/// most of it setting up its automation session, which even an empty app pays.
///
/// Only for an app that says it can start over: `kit/SlimReset.swift`, copied into the app, is how it says so. Before the
/// app is asked, what a launch would have cleared is cleared here (sheets, the keyboard), and `ProcessInfo.arguments`,
/// `.environment` and `UserDefaults` give what the new test asked for, as they would after a launch. `--without session` leaves
/// it out, and every launch is a real one.
@MainActor
enum Session {
    private struct Command: Decodable { let id, bundle: String; let arguments: [String]; let environment: [String: String] }
    private static var token: Int32 = 0
    private static var lastID: String?
    private static var replaced = false
    private static var current: Command?
    private static let lock = NSLock()   // for `arguments`: `ProcessInfo` is asked from any thread
    private nonisolated(unsafe) static var arguments: [String]?   // the running test's; nil until the app has started over

    static func start() {
        try? FileManager.default.removeItem(atPath: Shared.folder + "/session")
        NotificationCenter.default.addObserver(forName: .init("ios-slim.can-reset"), object: nil, queue: .main) { _ in
            MainActor.assumeIsolated {
                guard !replaced else { return }
                replaceArguments()
                guard replaced else { return }   // the next test would run with this one's arguments
                notify_register_dispatch(Shared.notification("launch"), &token, .main) { _ in
                    Task { @MainActor in await run() }
                }
                Shared.write(Bundle.main.bundleIdentifier ?? "", to: "session")
            }
        }
    }

    private static func run() async {
        // Another app that can start over may still be running. It hears this too, and must not answer for the one that is meant.
        guard let data = FileManager.default.contents(atPath: Shared.folder + "/launch.json"),
              let command = try? JSONDecoder().decode(Command.self, from: data), command.id != lastID,
              command.bundle == Bundle.main.bundleIdentifier else { return }
        lastID = command.id
        // Heard, whatever it takes: without this the test can't tell a busy app from one that isn't listening.
        Shared.write(command.id, to: "launch.heard")
        // The app has one reset for one root view: a second window, on an iPad, would keep what the last test left in it.
        let windows = UIApplication.shared.connectedScenes.filter { $0.session.role == .windowApplication }.count
        guard windows < 2, await clearScreen() else {
            Shared.write(command.id + " no", to: "launch.ack")   // that, or something won't close: a real launch, then
            return
        }
        use(command)
        await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
            var isFinished = false   // two copies of kit/SlimReset.swift both answer, and resuming twice is a crash
            let finished: @convention(block) () -> Void = {
                let isFirst = lock.withLock { defer { isFinished = true }; return !isFinished }
                if isFirst { done.resume() }
            }
            NotificationCenter.default.post(name: .init("ios-slim.reset"), object: nil, userInfo: ["done": finished as AnyObject])
        }
        Shared.write(command.id, to: "launch.ack")
    }

    /// A sheet the last test left open survives the app building its screens again, and covers the next test's.
    private static func clearScreen() async -> Bool {
        func dismissAll(_ controller: UIViewController) {
            controller.children.forEach(dismissAll)
            if controller.presentedViewController != nil { controller.dismiss(animated: false) }
        }
        func busy(_ controller: UIViewController) -> Bool {
            if let presented = controller.presentedViewController {
                // An open search field counts as a presentation, one that `dismiss` leaves up. It goes with its screen.
                if !(presented is UISearchController) || busy(presented) { return true }
            }
            return controller.transitionCoordinator != nil || controller.children.contains(where: busy)
        }
        let windows = visibleWindows
        for window in windows {
            window.endEditing(true)
            if let root = window.rootViewController { dismissAll(root) }
        }
        // `dismiss` returns before the presentation is gone, and a sheet presented meanwhile would be dropped.
        for _ in 0..<100 {
            if !windows.contains(where: { $0.rootViewController.map(busy) ?? false }) { return true }
            try? await Task.sleep(for: .milliseconds(50))
        }
        return false
    }

    /// `-key value` pairs, as a launch reads them: no value begins with a dash, and only what looks like a property list has to be one.
    private static func domain(_ arguments: [String]) -> [String: Any] {
        func parsed(_ text: String) -> Any? {
            guard let first = text.first(where: { !$0.isWhitespace }) else { return "" }
            guard "{(<\"".contains(first) else { return text }
            return try? PropertyListSerialization.propertyList(from: Data(text.utf8), format: nil)
        }
        var found: [String: Any] = [:], i = 0
        while i < arguments.count {
            if arguments[i].hasPrefix("-"), i + 1 < arguments.count, !arguments[i + 1].hasPrefix("-") {
                if let value = parsed(arguments[i + 1]) { found[String(arguments[i].dropFirst())] = value }
                i += 2
            } else { i += 1 }
        }
        return found
    }

    /// `ProcessInfo` read the launch's arguments once and keeps them, in a private subclass: replaced there. The environment
    /// it reads each time, so that is changed for real.
    private static func replaceArguments() {
        let subclass: AnyClass = object_getClass(ProcessInfo.processInfo) ?? ProcessInfo.self
        guard !replaced, let method = Shared.method(subclass, "arguments", "@16@0:8") else { return }
        typealias Get = @convention(c) (AnyObject, Selector) -> AnyObject
        let original = unsafeBitCast(method_getImplementation(method), to: Get.self)
        let get: @convention(block) (AnyObject) -> AnyObject = { info in
            let launched = original(info, NSSelectorFromString("arguments"))
            guard let now = lock.withLock({ arguments }) else { return launched }
            return ((launched as? [String] ?? []).prefix(1) + now) as NSArray
        }
        method_setImplementation(method, imp_implementationWithBlock(get))
        replaced = true
    }

    private static func use(_ command: Command) {
        // The last test's own variables go; the simulator's stay.
        for name in current.map({ Array($0.environment.keys) }) ?? Shared.launched { unsetenv(name) }
        for (name, value) in command.environment { setenv(name, value, 1) }
        CommandLine.arguments = Array(CommandLine.arguments.prefix(1)) + command.arguments
        UserDefaults.standard.setVolatileDomain(domain(command.arguments), forName: UserDefaults.argumentDomain)
        lock.withLock { arguments = command.arguments }
        current = command
    }
}

extension Shared {
    /// The names of the variables the test that launched the app had set.
    static let launched = (environment["IOS_SLIM_LAUNCHED"] ?? "").split(separator: ",").map(String.init)
}
