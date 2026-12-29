import notify
import XCTest

/// When a `tap()` starts and ends. The app says when its screen is still, when the tap has been handled, and whether it was lost
/// (`Stillness`, `Touches` and `Lost` in inject/app), in place of pauses long enough for the slowest case. `--without taps` leaves
/// all of it out, and the fast waits with it.
@MainActor
enum Taps {
    /// How long a tap that follows a wait lets the screen settle, at most. A tap on a button still sliding is dropped.
    static let settle = 0.3
    /// Set around `tap()`; a swipe, a long press or typing keeps XCTest's timing.
    nonisolated(unsafe) static var tapping = false
    /// Inside a test whose end asks `failIfLate`. Elsewhere, as in Swift Testing, a tap ends when XCTest says so.
    nonisolated(unsafe) static var watched = false
    nonisolated(unsafe) static weak var target: XCUIElement?
    nonisolated(unsafe) static var nowhere = 0   // how often XCTest has found no place in `target` to hit
    /// Why the app says that the last tap can't have done anything (inject/app/Lost.swift), if it does.
    nonisolated(unsafe) static var lost: String?
    /// Where XCTest last said an element can be hit, when it wasn't for a tap.
    nonisolated(unsafe) private static var place: AnyObject?
    nonisolated(unsafe) private static var inFlight: DispatchSemaphore?   // signaled at the last tap's real end
    private static var asks = 0

    // MARK: Before a tap

    /// False if one of them can't be replaced here.
    static func settleFirst() -> Bool {
        let tap = Waits.exchange("tap", #selector(XCUIElement.slimTap))
        return Waits.exchange("isHittable", #selector(XCUIElement.slimIsHittable)) && tap
    }

    /// What is left of `settle` since the last wait saw its element, or less: until the app says that nothing moves.
    static func settleAfterWait() {
        let limit = settle - Date().timeIntervalSince(Waits.lastSeen)
        guard limit > 0 else { return }
        asks += 1
        let start = Date(), request = "\(ProcessInfo.processInfo.processIdentifier) \(asks)"
        Shared.write(request, to: "still.request")
        notify_post(Shared.notification("still"))
        while true {
            let answer = Shared.read("still.ack")
            if answer == request + " still" { return }
            // Past the limit, only a sheet, a push or the keyboard on its way is worth waiting for.
            if Date().timeIntervalSince(start) >= (answer == request + " moving" ? 1.5 : limit) { return }
            RunLoop.current.run(until: Date().addingTimeInterval(0.005))
        }
    }

    // MARK: After a tap

    private final class Once: @unchecked Sendable {   // whoever claims it calls the tap's completion
        private let lock = NSLock()
        private var done = false
        func claim() -> Bool { lock.withLock { defer { done = true }; return !done } }
        var isDone: Bool { lock.withLock { done } }
    }

    /// Waits for the last tap's real end.
    nonisolated static func finishLast() {
        if inFlight?.wait(timeout: .now() + 20) == .timedOut { late.set("XCTest hasn't reported its end after 20 s") }
        inFlight = nil
    }

    private final class Late: @unchecked Sendable {   // what XCTest found wrong with a tap after the test had gone on
        private let lock = NSLock()
        private var error: String?
        func set(_ text: String) { lock.withLock { error = text } }
        var text: String? { lock.withLock { error } }
    }
    /// A new one for each test: an error that comes when its test is over fails no other.
    nonisolated(unsafe) private static var late = Late()

    static func failIfLate() {
        finishLast()
        if let error = late.text { XCTFail("a tap failed: \(error)") }
        late = Late()
    }

    /// XCTest sends every touch through this method and waits ~0.3 s for its completion, though the finger is down for 50 ms
    /// of that. For a plain `tap()` the completion is called as soon as the app says the finger has lifted. Finding the
    /// element, whether it is covered and waiting for idle stay XCTest's. The next event first waits for this one's real
    /// completion, and a tap that lands outside the app is never reported, so it takes as long as it always did.
    ///
    /// A device button doesn't go through that method, and fails the test while a touch is still ending. So it waits too, and if it
    /// can't be made to, no tap ends early.
    static func endEarly() {
        let daemon: AnyClass? = NSClassFromString("XCTRunnerDaemonSession")
        guard let method = Shared.method(daemon, "synthesizeEvent:completion:", "@32@0:8@16@?24"),
              let press = Shared.method(XCUIDevice.self, "pressButton:", "v24@0:8q16") else { return }
        let selector = NSSelectorFromString("synthesizeEvent:completion:")
        typealias Send = @convention(c) (AnyObject, Selector, AnyObject, @escaping Completion) -> AnyObject?
        let original = unsafeBitCast(method_getImplementation(method), to: Send.self)
        let send: @convention(block) (AnyObject, AnyObject, @escaping Completion) -> AnyObject? = { session, event, completion in
            finishLast()
            let endsEarly = tapping && watched && takesBoolAndError(completion as AnyObject)
            guard endsEarly else { return original(session, selector, event, completion) }
            let finished = DispatchSemaphore(value: 0), once = Once(), late = late, start = Date().timeIntervalSince1970
            inFlight = finished
            DispatchQueue.global(qos: .userInteractive).async { completeWhenHandled(completion, once, since: start) }
            return original(session, selector, event) { ok, error in
                if once.claim() { completion(ok, error) } else if !ok { late.set(error?.localizedDescription ?? "XCTest doesn't say why") }
                finished.signal()
            }
        }
        method_setImplementation(method, imp_implementationWithBlock(send))
        typealias Press = @convention(c) (AnyObject, Selector, Int) -> Void
        let originalPress = unsafeBitCast(method_getImplementation(press), to: Press.self)
        let finishThenPress: @convention(block) (AnyObject, Int) -> Void = { device, button in
            finishLast()
            originalPress(device, NSSelectorFromString("pressButton:"), button)
        }
        method_setImplementation(press, imp_implementationWithBlock(finishThenPress))
    }

    private typealias Completion = @convention(block) (Bool, NSError?) -> Void

    /// Reads `touch.ack` until the app says that a finger has lifted since `start`, for 2 s at most: "<time>" or "<time> lost: …".
    nonisolated private static func completeWhenHandled(_ completion: Completion, _ once: Once, since start: TimeInterval) {
        while !once.isDone, Date().timeIntervalSince1970 - start < 2 {
            let said = Shared.read("touch.ack")?.split(separator: " ", maxSplits: 1) ?? []
            guard let lifted = said.first.flatMap({ Double($0) }), lifted > start else { usleep(2000); continue }
            guard once.claim() else { return }
            lost = said.count > 1 ? String(said[1]) : nil
            return completion(true, nil)
        }
    }

    /// The method's types say only "a block". This one is called from here, and with other arguments it would crash.
    nonisolated private static func takesBoolAndError(_ block: AnyObject) -> Bool {
        let now = blockSignature(block).map { String(cString: $0) } ?? "?"
        if now == "v20@?0B8@\"NSError\"12" { return true }
        unfit("synthesizeEvent's completion (\(now))")
        return false
    }

    // MARK: A covered button

    /// XCTest asks where an element can be hit, tries to scroll it into view, and asks again. When the answer is still
    /// nowhere it taps the middle of the element anyway, whatever covers it, without a word. So the second answer waits up
    /// to 3 s for the element to be clear. Waiting here keeps it one tap.
    static func waitUntilUncovered() {
        guard let method = Shared.method(NSClassFromString("XCElementSnapshot"), "hitPoint:", "@24@0:8^@16") else { return }
        let selector = NSSelectorFromString("hitPoint:")
        typealias Find = @convention(c) (AnyObject, Selector, UnsafeMutableRawPointer?) -> AnyObject?
        let original = unsafeBitCast(method_getImplementation(method), to: Find.self)
        let find: @convention(block) (AnyObject, UnsafeMutableRawPointer?) -> AnyObject? = { asked, error in
            let found = original(asked, selector, error)
            guard tapping, Thread.isMainThread else { place = found; return found }
            guard isNowhere(found) else { return found }
            nowhere += 1
            guard nowhere > 1 else { return found }
            return placeOnceClear() ?? found
        }
        method_setImplementation(method, imp_implementationWithBlock(find))
    }

    nonisolated private static func isNowhere(_ found: AnyObject?) -> Bool {
        guard let result = found as? NSObject, result.responds(to: NSSelectorFromString("hitPoint")),
              let point = (result.value(forKey: "hitPoint") as? NSValue)?.cgPointValue else { return false }
        return point.x < 0 && point.y < 0   // off the screen: how XCTest says so
    }

    /// Where `target` can be hit, as soon as nothing covers it; nil if that takes more than 3 s.
    nonisolated private static func placeOnceClear() -> AnyObject? {
        tapping = false   // the looks below are not the tap
        defer { tapping = true }
        let start = Date()
        while Date().timeIntervalSince(start) < 3 {
            RunLoop.current.run(until: Date().addingTimeInterval(0.1))
            // XCTest's own check, which comes through `hitPoint:` too and sets `place`. It looks at the whole screen: a snapshot
            // of the element alone knows nothing of what is over it.
            place = nil
            let isHittable = MainActor.assumeIsolated { target?.isHittable == true }
            guard isHittable, let place, !isNowhere(place) else { continue }
            print(String(format: "ios-slim: a covered button was clear after %.1f s", Date().timeIntervalSince(start)))
            return place
        }
        print("ios-slim: a button stayed covered for 3 s; XCTest taps its middle")
        return nil
    }
}

@_silgen_name("_Block_signature") private func blockSignature(_ block: AnyObject) -> UnsafePointer<CChar>?

extension XCUIElement {
    @objc func slimTap() {
        Taps.settleAfterWait()
        tapOnce()
        // Once more, as a person would, but only when the app says that nothing can have come of it, and only if the button is
        // still there. The run's report names each one. A test of a button's first tap: setenv("IOS_SLIM_ONE_TAP", "1", 1).
        guard let why = Taps.lost, elementType != .application, elementType != .window else { return }
        guard getenv("IOS_SLIM_ONE_TAP") == nil else { return print("ios-slim: lost tap, left at one: \(self), \(why)") }
        Waits.lastSeen = Date()
        Taps.settleAfterWait()
        guard exists, isHittable else { return print("ios-slim: lost tap, gone since: \(self), \(why)") }
        print("ios-slim: lost tap, made again: \(self), \(why)")
        tapOnce()
    }

    private func tapOnce() {
        Taps.target = self
        Taps.nowhere = 0
        Taps.lost = nil
        Taps.tapping = true
        slimTap()   // XCTest's own: the two were exchanged
        Taps.tapping = false
        Taps.target = nil
    }

    /// Asked while a page is on its way in, XCTest fails the test ("Activation point invalid") instead of answering.
    @objc func slimIsHittable() -> Bool {
        if !Taps.tapping { Taps.settleAfterWait() }
        return slimIsHittable()
    }
}
