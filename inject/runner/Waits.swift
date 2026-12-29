import XCTest

/// XCTest's own waits look about once a second, so each costs ~1 s even when the answer is already true. These have the
/// same contract and look whenever the screen has changed. `--without waits` leaves this file out.
@MainActor
enum Waits {
    /// When the element a wait returned last first existed, or was gone; the next tap settles from there.
    static var lastSeen = Date.distantPast
    private(set) static var skipsAnimations = false

    static func install() {
        exchange("waitForExistenceWithTimeout:", #selector(XCUIElement.slimWaitForExistence(timeout:)))
        exchange("waitForNonExistenceWithTimeout:", #selector(XCUIElement.slimWaitForNonExistence(timeout:)))
    }

    /// `exists` on a plain query (`app.buttons["x"]`) reads the whole screen; on its `firstMatch` XCTest stops at the first
    /// hit. Whether something matches at all is the same question, so every check asks it the second way. Acting on an
    /// element is unchanged: a tap on a query that matches two still fails.
    static func useFirstMatch() { exchange("exists", #selector(XCUIElement.slimExists)) }

    /// Before each action XCTest waits for the app to be idle and for its animations to report done. Now and then the second
    /// never comes, and the test hangs for a minute. With animations off, idle alone is enough.
    static func skipAnimationsIdle() {
        // The short spelling (`...AnimationsIdle:isPreEvent:`) calls this one, so this covers both.
        let name = "waitForQuiescenceIncludingAnimationsIdle:usingActivity:isPreEvent:"
        guard let method = Shared.method(NSClassFromString("XCUIApplicationProcess"), name, "v28@0:8B16B20B24") else { return }
        typealias Wait = @convention(c) (AnyObject, Selector, Bool, Bool, Bool) -> Void
        let original = unsafeBitCast(method_getImplementation(method), to: Wait.self)
        let wait: @convention(block) (AnyObject, Bool, Bool, Bool) -> Void = { process, _, usingActivity, isPreEvent in
            original(process, NSSelectorFromString(name), false, usingActivity, isPreEvent)
        }
        method_setImplementation(method, imp_implementationWithBlock(wait))
        skipsAnimations = true
    }

    /// Puts our method of `XCUIElement` in the place of XCTest's, and XCTest's under our name. False if the types of the two differ.
    @discardableResult static func exchange(_ theirs: String, _ ours: Selector) -> Bool {
        guard let replacement = class_getInstanceMethod(XCUIElement.self, ours), let types = method_getTypeEncoding(replacement),
              let original = Shared.method(XCUIElement.self, theirs, String(cString: types)) else { return false }
        method_exchangeImplementations(original, replacement)
        return true
    }
}

extension XCUIElement {
    // After the exchange each of these names calls XCTest's own.
    @objc func slimExists() -> Bool {
        self is XCUIApplication ? slimExists() : firstMatch.slimExists()
    }

    @objc func slimWaitForExistence(timeout: TimeInterval) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        var watch = ChangeWatch()
        while true {
            if exists {
                watch.found("\(self)")
                Waits.lastSeen = Date()
                return true
            }
            if Date() >= deadline { return false }
            watch.pause(until: deadline)
        }
    }

    @objc func slimWaitForNonExistence(timeout: TimeInterval) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        var watch = ChangeWatch()
        while exists {
            if Date() >= deadline { return false }
            watch.pause(until: deadline)
        }
        watch.found("gone: \(self)")
        Waits.lastSeen = Date()
        return true
    }
}
