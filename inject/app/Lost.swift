import UIKit

/// What became of the last taps. On a busy Mac one now and then does nothing: it lands on a button or a menu's item that is
/// made anew under the finger, or on a screen that has only just come in. `why` is said only where surely no action ran, so
/// that the test may tap again (inject/runner/Taps.swift). The last eight (`taps.log`) are in a failure's evidence.
///
/// While the finger is down this only takes notes. Spelling out SwiftUI's types took 75 ms after a launch, and a switch then missed
/// its tap (docs/lessons.md). `--without taps` leaves it out.
@MainActor
final class Lost {
    static let shared = Lost()
    private var lines: [String] = []
    private var isDown = false
    private var began = Date.distantPast, place = CGPoint.zero
    private var target: AnyClass?   // the type of the view the finger landed on
    private weak var view: UIView?
    private weak var menu: UIView?   // the open one it is in
    private var screens: [(type: AnyClass, isGoing: Bool)] = []   // those on their way in or out as it landed
    private var changes: [(gesture: ObjectIdentifier, type: AnyClass, state: Int)] = []
    /// " lost: …" after a tap that did nothing, else empty.
    private(set) var why = ""

    /// nil if gestures can't be watched: a tap on SwiftUI would always look as if nothing had listened, and be made twice.
    private init?() {
        // UIKit calls this for every change of a gesture's state, SwiftUI's own gestures included.
        guard let method = Shared.method(UIGestureRecognizer.self, "setState:", "v24@0:8q16") else { return nil }
        typealias SetState = @convention(c) (UIGestureRecognizer, Selector, Int) -> Void
        let original = unsafeBitCast(method_getImplementation(method), to: SetState.self)
        let setState: @convention(block) (UIGestureRecognizer, Int) -> Void = { gesture, state in
            if self.isDown { self.changes.append((ObjectIdentifier(gesture), type(of: gesture), state)) }
            original(gesture, NSSelectorFromString("setState:"), state)
        }
        method_setImplementation(method, imp_implementationWithBlock(setState))
    }

    func before(_ touches: Set<UITouch>) {
        guard let touch = touches.first, touch.phase == .began else { return }
        (began, place, view, isDown, changes) = (Date(), touch.location(in: nil), touch.view, true, [])
        target = touch.view.map { type(of: $0) }
        let viewAndParents = sequence(first: touch.view) { $0?.superview }.compactMap { $0 }
        menu = viewAndParents.last { strncmp(object_getClassName($0), "_UIContextMenu", 14) == 0 }
        screens = moving(touch.window)
    }

    func after(_ touches: Set<UITouch>) {
        guard isDown, let touch = touches.first, touch.phase == .ended || touch.phase == .cancelled else { return }
        let held = Date().timeIntervalSince(began), cancelled = touch.phase == .cancelled
        // After whatever the tap set off on this turn of the run loop.
        DispatchQueue.main.async { [self] in
            isDown = false
            let gestures = spelledOut()
            why = cancelled || held > 0.5 ? "" : reason(gestures)
            lines.append(line(gestures, held: held, cancelled: cancelled))
            lines = lines.suffix(8)
            Shared.write(lines.joined(separator: "\n"), to: "taps.log")
        }
    }

    /// The type of each gesture that took part, and the states it went through: " began ended".
    private func spelledOut() -> [(name: String, states: String)] {
        let words = ["possible", "began", "changed", "ended", "cancelled", "failed"]
        return Dictionary(grouping: changes, by: \.gesture).values.compactMap { changes in
            let name = String(describing: changes[0].type)
            guard !name.hasPrefix("_UI") else { return nil }   // the system's own, on every tap
            return (name, changes.map { " " + (words.indices.contains($0.state) ? words[$0.state] : "\($0.state)") }.joined())
        }
    }

    /// The tap's line in `taps.log`: when, where and on what, for how long, what the gestures made of it, and `why`.
    private func line(_ gestures: [(name: String, states: String)], held: TimeInterval, cancelled: Bool) -> String {
        var line = String(format: "%.3f (%.0f, %.0f) on ", began.timeIntervalSince1970, place.x, place.y) + targetName.prefix(60)
        for screen in screens { line += ", \(String(describing: screen.type).prefix(40)) \(screen.isGoing ? "going" : "coming in")" }
        line += String(format: ", %.0f ms", held * 1000) + (cancelled ? ", CANCELLED" : "")
        if view?.window == nil { line += ", what it landed on is gone" }
        return line + ": " + (gestures.isEmpty ? "no gesture" : gestures.map(+).sorted().joined(separator: ", ")) + why
    }

    private var targetName: String { target.map { String(describing: $0) } ?? "nothing" }

    /// A text field or a list's row takes its taps in other ways, so nothing is said of those. An item that runs
    /// takes the whole menu with it and one that opens a submenu stays, so an item that is gone from a menu that isn't was made
    /// anew. A gesture that has ended ran its action, also if it is back at "possible" by now.
    private func reason(_ gestures: [(name: String, states: String)]) -> String {
        if menu?.window != nil, view?.window == nil { return " lost: the menu changed under the finger" }
        let ranOrScrolled = gestures.contains { $0.states.contains(" ended") || $0.name.contains("Pan") }
        if ranOrScrolled { return "" }
        let calledOff = gestures.contains { $0.name.contains("UIKitResponder") && $0.states.hasPrefix(" began") }
        if calledOff { return " lost: called off with the finger down" }
        let isSwiftUI = targetName.hasPrefix("HostingView") || targetName.hasPrefix("UIKitBarItemHost")
        return gestures.isEmpty && isSwiftUI ? " lost: nothing was listening" : ""
    }

    private func moving(_ window: UIWindow?) -> [(type: AnyClass, isGoing: Bool)] {
        sequence(first: window?.rootViewController) { $0?.presentedViewController }.compactMap { $0 }.filter {
            $0.isBeingPresented || $0.isBeingDismissed || $0.transitionCoordinator != nil
        }.map { (type(of: $0), $0.isBeingDismissed) }
    }
}
