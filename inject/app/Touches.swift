import UIKit

/// Tells the test when a tap has reached the app and been handled (`touch.ack`: when the last finger lifted, and `Lost.why`),
/// so the test can go on. XCTest holds every tap for ~0.3 s, most of it a pause after the finger is up. `--without taps` leaves
/// it out.
@MainActor
enum Touches {
    static func start() {
        guard let method = Shared.method(UIApplication.self, "sendEvent:", "v24@0:8@16") else { return }
        typealias Send = @convention(c) (UIApplication, Selector, UIEvent) -> Void
        let original = unsafeBitCast(method_getImplementation(method), to: Send.self)
        let acknowledges = Shared.has("touch"), hurries = Shared.has("scroll")
        let lost = acknowledges && Shared.has("lost") ? Lost.shared : nil
        let send: @convention(block) (UIApplication, UIEvent) -> Void = { app, event in
            let touches = event.type == .touches ? event.allTouches ?? [] : []
            let lifted = !touches.isEmpty && touches.allSatisfy { $0.phase == .ended }
            lost?.before(touches)
            original(app, #selector(UIApplication.sendEvent(_:)), event)
            lost?.after(touches)
            guard lifted else { return }
            let time = Date().timeIntervalSince1970
            if hurries { Scrolls.shared.fingerLifted() }
            // After whatever the tap set off on this turn of the run loop.
            if acknowledges { DispatchQueue.main.async { Shared.write("\(time)\(lost?.why ?? "")", to: "touch.ack") } }
        }
        method_setImplementation(method, imp_implementationWithBlock(send))
    }
}

/// A swipe leaves a list coasting for ~2 s, and XCTest waits it out before the next step. This puts the list at once where
/// it would have come to rest: the speed UIKit is slowing down from and its rate give the distance. Left alone: sideways and
/// paged scrolling, and a list pulled past its end (that bounce is pull to refresh). `--without scroll` leaves it out.
@MainActor
private final class Scrolls: NSObject {
    static let shared = Scrolls()
    private var link: CADisplayLink?
    private var frames = 0

    func fingerLifted() {
        frames = 0
        guard link == nil else { return }
        // UIKit starts the coasting within a frame or two of the finger lifting.
        link = CADisplayLink(target: self, selector: #selector(frame))
        link?.add(to: .main, forMode: .common)
    }

    @objc private func frame() {
        frames += 1
        visibleWindows.forEach(settle)
        guard frames >= 5 else { return }
        link?.invalidate()
        link = nil
    }

    private func settle(_ view: UIView) {
        if let scroll = view as? UIScrollView, scroll.isDecelerating, !scroll.isPagingEnabled { hurry(scroll) }
        for child in view.subviews { settle(child) }
    }

    /// Its speed, in points per millisecond.
    private static let speed = "_verticalVelocity"
    /// About where UIKit calls it stopped: from here it goes one more point.
    private static let crawl = 0.012
    private static let hasSpeed: Bool = {
        let stored = class_getInstanceVariable(UIScrollView.self, speed)
        if let stored, ivar_getTypeEncoding(stored).map({ String(cString: $0) }) == "d" { return true }
        unfit("UIScrollView's " + speed)
        return false
    }()

    /// Moves it to a point short of where it would come to rest and lets it crawl the rest, so UIKit ends the scrolling
    /// itself. Stopped from here (`setContentOffset`), the next drag was taken for more scrolling.
    private func hurry(_ scroll: UIScrollView) {
        // An app's subclass may forbid reading stored values by name, which would then raise an exception.
        guard Self.hasSpeed, type(of: scroll).accessInstanceVariablesDirectly else { return }
        guard let velocity = scroll.value(forKey: Self.speed) as? Double, abs(velocity) > Self.crawl * 2 else { return }
        let top = -scroll.adjustedContentInset.top
        let bottom = max(top, scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height)
        let now = scroll.contentOffset.y
        guard now >= top, now <= bottom else { return }
        // Each millisecond leaves this much of the speed, so what is still to come adds up to speed * rate / (1 - rate).
        let rate = scroll.decelerationRate.rawValue, goesDown = velocity > 0
        let crawl = goesDown ? Self.crawl : -Self.crawl
        let rest = now + CGFloat(velocity - crawl) * (rate / (1 - rate))
        // Never backwards, and not to the very end, where it would bounce.
        scroll.bounds.origin.y = goesDown ? max(now, min(rest, bottom - 1)) : min(now, max(rest, top + 1))
        scroll.setValue(crawl, forKey: Self.speed)
    }
}
