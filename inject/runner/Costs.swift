import XCTest

/// Where a test's time goes, by kind of call to XCTest: `ios-slim test --costs` prints one "costs:" line per test,
/// `name count seconds`, each call without the ones inside it. XCTest's own log has no line for reading a label or a frame.
/// Nothing is replaced without `--costs`.
@MainActor
enum Costs {
    private static var isOn = false
    private static var counts: [String: Int] = [:], seconds: [String: TimeInterval] = [:]
    private static var inner: [TimeInterval] = []   // for each call still going: what those inside it have taken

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

    private typealias Ask = @convention(c) (AnyObject, Selector) -> Bool
    private typealias Read = @convention(c) (AnyObject, Selector) -> AnyObject?
    private typealias Act = @convention(c) (AnyObject, Selector) -> Void
    private typealias Frame = @convention(c) (AnyObject, Selector) -> CGRect
    private typealias Count = @convention(c) (AnyObject, Selector) -> Int
    private typealias Wait = @convention(c) (AnyObject, Selector, TimeInterval) -> Bool
    private typealias TypeText = @convention(c) (AnyObject, Selector, NSString) -> Void
    private typealias Idle = @convention(c) (AnyObject, Selector, Bool, Bool, Bool) -> Void

    /// Called last, so that it times what the rest of the library put in place.
    static func install() {
        isOn = true
        wrap(XCUIElement.self, ["isHittable", "isEnabled", "isSelected"], "B16@0:8", as: Ask.self) { name, original, selector in
            { element in run(name) { original(element, selector) } } as @convention(block) (AnyObject) -> Bool
        }
        wrap(XCUIElement.self, ["exists"], "B16@0:8", as: Ask.self) { name, original, selector in
            let yesOrNo = { $0 ? "exists-yes" : "exists-no" }
            return { element in run(name, as: yesOrNo) { original(element, selector) } } as @convention(block) (AnyObject) -> Bool
        }
        let texts = ["label", "value", "identifier", "placeholderValue"]
        wrap(XCUIElement.self, texts, "@16@0:8", as: Read.self) { name, original, selector in
            { element in run(name) { original(element, selector) } } as @convention(block) (AnyObject) -> AnyObject?
        }
        let gestures = ["tap", "doubleTap", "swipeUp", "swipeDown", "swipeLeft", "swipeRight"]
        wrap(XCUIElement.self, gestures, "v16@0:8", as: Act.self) { name, original, selector in
            { element in run(name) { original(element, selector) } } as @convention(block) (AnyObject) -> Void
        }
        wrap(XCUIApplication.self, ["launch"], "v16@0:8", as: Act.self) { name, original, selector in
            { app in run(name) { original(app, selector) } } as @convention(block) (AnyObject) -> Void
        }
        wrap(XCUIElement.self, ["frame"], "{CGRect={CGPoint=dd}{CGSize=dd}}16@0:8", as: Frame.self) { name, original, selector in
            { element in run(name) { original(element, selector) } } as @convention(block) (AnyObject) -> CGRect
        }
        wrap(XCUIElementQuery.self, ["count"], "Q16@0:8", as: Count.self) { name, original, selector in
            { query in run(name) { original(query, selector) } } as @convention(block) (AnyObject) -> Int
        }
        let waits = ["waitForExistenceWithTimeout:", "waitForNonExistenceWithTimeout:"]
        wrap(XCUIElement.self, waits, "B24@0:8d16", as: Wait.self) { _, original, selector in
            { element, limit in
                run("wait-pauses") { original(element, selector, limit) }
            } as @convention(block) (AnyObject, TimeInterval) -> Bool
        }
        wrap(XCUIElement.self, ["typeText:"], "v24@0:8@16", as: TypeText.self) { _, original, selector in
            { element, text in run("typeText") { original(element, selector, text) } } as @convention(block) (AnyObject, NSString) -> Void
        }
        let idle = "waitForQuiescenceIncludingAnimationsIdle:usingActivity:isPreEvent:"
        wrap(NSClassFromString("XCUIApplicationProcess"), [idle], "v28@0:8B16B20B24", as: Idle.self) { _, original, selector in
            { app, a, b, c in run("idle") { original(app, selector, a, b, c) } } as @convention(block) (AnyObject, Bool, Bool, Bool) -> Void
        }
    }

    /// `time`, for the blocks above. A test may also read an element on another thread: that isn't counted.
    private nonisolated static func run<R>(_ name: String, as named: (R) -> String? = { _ in nil }, _ body: () -> R) -> R {
        guard Thread.isMainThread else { return body() }
        nonisolated(unsafe) var result: R?
        nonisolated(unsafe) let body = body, named = named
        MainActor.assumeIsolated { result = time(name, body, as: named) }
        return result!
    }

    /// Replaces each method whose types are those in `encoding` with the block that `make` returns. `make` gets the method's name,
    /// what was there before, which the block has to call, and its selector. `F` must say in C what `encoding` says.
    private static func wrap<F>(_ type: AnyClass?, _ names: [String], _ encoding: String, as: F.Type,
                                _ make: (String, F, Selector) -> Any) {
        for name in names {
            guard let method = Shared.method(type, name, encoding) else { continue }
            let original = unsafeBitCast(method_getImplementation(method), to: F.self)
            method_setImplementation(method, imp_implementationWithBlock(make(name, original, NSSelectorFromString(name))))
        }
    }
}
