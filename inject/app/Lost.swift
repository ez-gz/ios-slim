import UIKit

/// What became of the last taps. On a busy Mac one now and then does nothing: it lands on a button or a menu's item that is
/// made anew under the finger, or on a screen that has only just come in. `why` is said only where surely no action ran, so
/// that the test may tap again (inject/runner/Taps.swift). The last eight (`taps.log`) are in a failure's evidence.
/// `--without taps` leaves it out.
@MainActor
final class Lost {
    static let shared = Lost()
    private var lines: [String] = []
    private var began = Date.distantPast
    private var start = ""   // where the finger came down, and on what
    private weak var view: UIView?
    private weak var menu: UIView?   // the open one the finger landed in
    private var isDown = false
    /// The type of each gesture that took part in this tap, and the states it went through: " began ended".
    private var states: [ObjectIdentifier: (name: String, states: String)] = [:]
    /// " lost: …" after a tap that did nothing, else empty.
    private(set) var why = ""

    /// nil if gestures can't be watched: a tap on SwiftUI would always look as if nothing had listened, and be made twice.
    private init?() {
        // UIKit calls this for every change of a gesture's state, SwiftUI's own gestures included.
        guard let method = Shared.method(UIGestureRecognizer.self, "setState:", "v24@0:8q16") else { return nil }
        typealias SetState = @convention(c) (UIGestureRecognizer, Selector, Int) -> Void
        let original = unsafeBitCast(method_getImplementation(method), to: SetState.self)
        let setState: @convention(block) (UIGestureRecognizer, Int) -> Void = { gesture, state in
            if self.isDown { self.note(gesture, state) }
            original(gesture, NSSelectorFromString("setState:"), state)
        }
        method_setImplementation(method, imp_implementationWithBlock(setState))
    }

    private func note(_ gesture: UIGestureRecognizer, _ state: Int) {
        let name = typeName(gesture)
        guard !name.hasPrefix("_UI") else { return }   // the system's own, on every tap
        let words = ["possible", "began", "changed", "ended", "cancelled", "failed"]
        states[ObjectIdentifier(gesture), default: (name, "")].states += " " + (words.indices.contains(state) ? words[state] : "\(state)")
    }

    func before(_ touches: Set<UITouch>) {
        guard let touch = touches.first, touch.phase == .began else { return }
        (began, view, isDown, states) = (Date(), touch.view, true, [:])
        let viewAndParents = sequence(first: touch.view) { $0?.superview }.compactMap { $0 }
        menu = viewAndParents.last { typeName($0).hasPrefix("_UIContextMenu") }
        let place = touch.location(in: nil)
        let target = touch.view.map { String(typeName($0).prefix(60)) } ?? "nothing"
        start = "(\(Int(place.x)), \(Int(place.y))) on \(target)\(moving(touch.window))"
    }

    func after(_ touches: Set<UITouch>) {
        guard isDown, let touch = touches.first, touch.phase == .ended || touch.phase == .cancelled else { return }
        let held = Date().timeIntervalSince(began), cancelled = touch.phase == .cancelled
        // After whatever the tap set off on this turn of the run loop.
        DispatchQueue.main.async { [self] in
            isDown = false
            why = cancelled || held > 0.5 ? "" : reason()
            lines.append(line(held: held, cancelled: cancelled))
            lines = lines.suffix(8)
            Shared.write(lines.joined(separator: "\n"), to: "taps.log")
        }
    }

    /// The tap's line in `taps.log`: when, where and on what, for how long, what the gestures made of it, and `why`.
    private func line(held: TimeInterval, cancelled: Bool) -> String {
        let time = String(format: "%.3f ", began.timeIntervalSince1970), length = String(format: ", %.0f ms", held * 1000)
        let ending = cancelled ? ", CANCELLED" : "", gone = view?.window == nil ? ", what it landed on is gone" : ""
        let gestures = states.values.map { $0.name + $0.states }.sorted().joined(separator: ", ")
        return time + start + length + ending + gone + ": " + (gestures.isEmpty ? "no gesture" : gestures) + why
    }

    /// A text field or a list's row takes its taps in other ways, so nothing is said of those. An item that runs
    /// takes the whole menu with it and one that opens a submenu stays, so an item that is gone from a menu that isn't was made
    /// anew. A gesture that has ended ran its action, also if it is back at "possible" by now.
    private func reason() -> String {
        if menu?.window != nil, view?.window == nil { return " lost: the menu changed under the finger" }
        let ranOrScrolled = states.values.contains { $0.states.contains(" ended") || $0.name.contains("Pan") }
        if ranOrScrolled { return "" }
        let calledOff = states.values.contains { $0.name.contains("UIKitResponder") && $0.states.hasPrefix(" began") }
        if calledOff { return " lost: called off with the finger down" }
        let name = view.map { typeName($0) } ?? ""
        let isSwiftUI = name.hasPrefix("HostingView") || name.hasPrefix("UIKitBarItemHost")
        return states.isEmpty && isSwiftUI ? " lost: nothing was listening" : ""
    }

    /// ", X coming in" while a screen is on its way in or out.
    private func moving(_ window: UIWindow?) -> String {
        var screen = window?.rootViewController, found = ""
        while let now = screen {
            if now.isBeingPresented || now.isBeingDismissed || now.transitionCoordinator != nil {
                found += ", \(typeName(now).prefix(40)) \(now.isBeingDismissed ? "going" : "coming in")"
            }
            screen = now.presentedViewController
        }
        return found
    }

    private func typeName(_ object: AnyObject) -> String { String(describing: type(of: object)) }
}
