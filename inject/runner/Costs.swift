import XCTest

/// Where a test's time goes, by kind of call to XCTest: `ios-slim test --costs` prints one "costs:" line per test,
/// `name count seconds`, each call without the ones inside it. XCTest's own log has no line for reading a label or a frame.
/// Nothing is replaced without `--costs`.
@MainActor
enum Costs {
    private static var isOn = false
    private static var counts: [String: Int] = [:], seconds: [String: TimeInterval] = [:]
    private static var inner: [TimeInterval] = []

    static func time<T>(_ name: String, _ body: () -> T, as named: (T) -> String? = { _ in nil }) -> T {
        guard isOn else { return body() }
        let start = Date()
        inner.append(0)
        let result = body()
        let total = Date().timeIntervalSince(start), name = named(result) ?? name
        counts[name, default: 0] += 1
        seconds[name, default: 0] += total - inner.removeLast()
        if !inner.isEmpty { inner[inner.count - 1] += total }
        return result
    }

    static func report(_ took: TimeInterval) {
        guard isOn else { return }
        let parts = seconds.sorted { $0.value > $1.value }.map { String(format: "%@ %d %.2f", $0.key, counts[$0.key] ?? 0, $0.value) }
        print(String(format: "costs: all 1 %.2f; ", took) + parts.joined(separator: "; "))
        (counts, seconds) = ([:], [:])
    }

    /// Called last, so that it times what the rest of the library put in place.
    static func install() {
        isOn = true
        for name in ["isHittable", "isEnabled", "isSelected", "exists"] {
            wrap(XCUIElement.self, name, "B16@0:8", as: (@convention(c) (AnyObject, Selector) -> Bool).self) { call in
                { object in run(name, as: { name == "exists" ? ($0 ? "exists-yes" : "exists-no") : nil }) { call(object, NSSelectorFromString(name)) } } as @convention(block) (AnyObject) -> Bool
            }
        }
        for name in ["label", "value", "identifier", "placeholderValue"] {
            wrap(XCUIElement.self, name, "@16@0:8", as: (@convention(c) (AnyObject, Selector) -> AnyObject?).self) { call in
                { object in run(name) { call(object, NSSelectorFromString(name)) } } as @convention(block) (AnyObject) -> AnyObject?
            }
        }
        for name in ["tap", "doubleTap", "swipeUp", "swipeDown", "swipeLeft", "swipeRight"] {
            wrap(XCUIElement.self, name, "v16@0:8", as: (@convention(c) (AnyObject, Selector) -> Void).self) { call in
                { object in run(name) { call(object, NSSelectorFromString(name)) } } as @convention(block) (AnyObject) -> Void
            }
        }
        wrap(XCUIApplication.self, "launch", "v16@0:8", as: (@convention(c) (AnyObject, Selector) -> Void).self) { call in
            { object in run("launch") { call(object, NSSelectorFromString("launch")) } } as @convention(block) (AnyObject) -> Void
        }
        wrap(XCUIElement.self, "frame", "{CGRect={CGPoint=dd}{CGSize=dd}}16@0:8", as: (@convention(c) (AnyObject, Selector) -> CGRect).self) { call in
            { object in run("frame") { call(object, NSSelectorFromString("frame")) } } as @convention(block) (AnyObject) -> CGRect
        }
        wrap(XCUIElementQuery.self, "count", "Q16@0:8", as: (@convention(c) (AnyObject, Selector) -> Int).self) { call in
            { object in run("count") { call(object, NSSelectorFromString("count")) } } as @convention(block) (AnyObject) -> Int
        }
        for name in ["waitForExistenceWithTimeout:", "waitForNonExistenceWithTimeout:"] {
            wrap(XCUIElement.self, name, "B24@0:8d16", as: (@convention(c) (AnyObject, Selector, TimeInterval) -> Bool).self) { call in
                { object, limit in run("wait-pauses") { call(object, NSSelectorFromString(name), limit) } } as @convention(block) (AnyObject, TimeInterval) -> Bool
            }
        }
        wrap(XCUIElement.self, "typeText:", "v24@0:8@16", as: (@convention(c) (AnyObject, Selector, NSString) -> Void).self) { call in
            { object, text in run("typeText") { call(object, NSSelectorFromString("typeText:"), text) } } as @convention(block) (AnyObject, NSString) -> Void
        }
        let idle = "waitForQuiescenceIncludingAnimationsIdle:usingActivity:isPreEvent:"
        wrap(NSClassFromString("XCUIApplicationProcess"), idle, "v28@0:8B16B20B24", as: (@convention(c) (AnyObject, Selector, Bool, Bool, Bool) -> Void).self) { call in
            { app, a, b, c in run("idle") { call(app, NSSelectorFromString(idle), a, b, c) } } as @convention(block) (AnyObject, Bool, Bool, Bool) -> Void
        }
    }

    private nonisolated static func run<R>(_ name: String, as named: (R) -> String? = { _ in nil }, _ body: () -> R) -> R {
        nonisolated(unsafe) var result: R?
        nonisolated(unsafe) let body = body, named = named
        MainActor.assumeIsolated { result = time(name, body, as: named) }
        return result!
    }

    private static func wrap<F>(_ type: AnyClass?, _ name: String, _ encoding: String, as: F.Type, _ make: (F) -> Any) {
        guard let method = Shared.method(type, name, encoding) else { return }
        method_setImplementation(method, imp_implementationWithBlock(make(unsafeBitCast(method_getImplementation(method), to: F.self))))
    }
}
