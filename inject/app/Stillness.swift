import notify
import UIKit

/// Tells the test when a tap can go off. A tap on something still sliding into place is dropped. So the test asks
/// (`still.request` and a Darwin notification), and taps at the answer (`still.ack`), when three frames in a row were drawn the
/// same under the finger. A spinner elsewhere never stops, and doesn't count. But if anything on the screen has moved, the
/// button may have too, and the answer is "settled" in place of "still": the test then looks where it is now. While a sheet, a
/// push or the keyboard is on its way the answer is "moving". `--without taps` leaves this out.
@MainActor
final class Stillness: NSObject {
    private static let shared = Stillness()
    private static let framesNeeded = 3
    private var token: Int32 = 0
    private var link: CADisplayLink?
    /// The test's question, when it came, and the last answer to it.
    private var request = "", asked = 0.0, answered = ""
    private var point: CGPoint?, moved = false
    /// The last frame, and how many frames before it had the same under the finger.
    private var last: (spot: Int, screen: Int)?, same = 0
    private var keyboardMoving = false

    static func start() { shared.start() }

    private func start() {
        for (name, moving) in [(UIResponder.keyboardWillShowNotification, true), (UIResponder.keyboardDidShowNotification, false),
                               (UIResponder.keyboardWillHideNotification, true), (UIResponder.keyboardDidHideNotification, false)] {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.keyboardMoving = moving }
            }
        }
        notify_register_dispatch(Shared.notification("still"), &token, .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.begin() }
        }
    }

    private func begin() {
        guard let asking = Shared.read("still.request") else { return }
        (request, last, same, answered, asked) = (asking, nil, 0, "", CACurrentMediaTime())
        let parts = asking.split(separator: " ")
        point = nil
        moved = false
        if parts.count == 4, let x = Double(parts[2]), let y = Double(parts[3]) { point = CGPoint(x: x, y: y) }
        guard link == nil else { return }
        link = CADisplayLink(target: self, selector: #selector(frame))
        link?.add(to: .main, forMode: .common)
    }

    @objc private func frame() {
        let now = look()
        if now == nil || (last != nil && now?.screen != last?.screen) { moved = true }
        same = now != nil && now?.spot == last?.spot ? same + 1 : 0
        last = now
        let still = same >= Self.framesNeeded - 1
        if still { answer(moved ? "settled" : "still") } else if now == nil { answer("moving") }
        // The test doesn't wait longer for something that never stops, and measuring every frame takes the app's time.
        let givesUp = CACurrentMediaTime() - asked > (answered == "moving" ? 1.5 : 0.5)
        guard still || givesUp else { return }
        if !still { answer("settled") }
        link?.invalidate()
        link = nil
    }

    private func answer(_ state: String) {
        guard state != answered else { return }
        answered = state
        Shared.write("\(request) \(state)", to: "still.ack")
    }

    /// How this frame is drawn: under the finger, and everywhere. Without a point to look at the two are the same.
    private struct Look { var spot = Hasher(), screen = Hasher() }

    /// Nil while something is known to be on its way.
    private func look() -> (spot: Int, screen: Int)? {
        let windows = visibleWindows
        guard !keyboardMoving, !windows.isEmpty else { return nil }
        // XCTest counts from the corner of the upright display. Turned, or with a window that fills only a part of it, the app doesn't.
        let sameAxes = windows.allSatisfy {
            guard let scene = $0.windowScene else { return false }
            return scene.interfaceOrientation == .portrait && scene.coordinateSpace.bounds == scene.screen.bounds
        }
        var look = Look()
        for window in windows {
            if let root = window.rootViewController, moving(root) { return nil }
            guard add(window.layer, at: sameAxes ? point : nil, to: &look) else { return nil }
        }
        return (look.spot.finalize(), look.screen.finalize())
    }

    private func moving(_ controller: UIViewController) -> Bool {
        let itself = controller.transitionCoordinator != nil || controller.isBeingPresented || controller.isBeingDismissed
        // A child answers with its parent's sheet. Asked for that each time, the work would double with every sheet on a sheet.
        let sheet = controller.presentedViewController.flatMap { $0.presentingViewController === controller ? $0 : nil }
        return itself || sheet.map(moving) == true || controller.children.contains(where: moving)
    }

    /// Adds a layer and all that is in it; few layers clip, so what is in it can reach past it. `point` is the finger's, as the layer
    /// around it counts. False when there is a list under it that is still coasting: a tap would only stop it.
    private func add(_ layer: CALayer, at point: CGPoint?, to look: inout Look) -> Bool {
        let drawn = layer.presentation() ?? layer, inside = point.map(drawn.inside)
        let isUnderFinger = inside.map(drawn.bounds.contains) ?? true
        if isUnderFinger, let scroll = layer.delegate as? UIScrollView, scroll.isDecelerating || scroll.isDragging { return false }
        // Where it is drawn (m41, m42: its shift; m11: its scale). Less than a point doesn't count: the end of a spring goes on unseen
        // for half a second.
        let place = [drawn.position.x, drawn.position.y, drawn.bounds.origin.x, drawn.bounds.origin.y, drawn.bounds.width,
                     drawn.bounds.height, drawn.transform.m41, drawn.transform.m42, drawn.transform.m11 * 100].map { $0.rounded() }
        look.screen.combine(ObjectIdentifier(layer))
        look.screen.combine(place)
        look.screen.combine((drawn.opacity * 100).rounded())
        if isUnderFinger {
            look.spot.combine(ObjectIdentifier(layer))
            look.spot.combine(place)
            look.spot.combine((drawn.opacity * (point == nil ? 100 : 10)).rounded())   // nearly there is there, for a finger
            look.spot.combine(inside?.x.rounded())   // changes when a layer around it moves
            look.spot.combine(inside?.y.rounded())
        }
        guard !layer.isHidden else { return true }
        return (layer.sublayers ?? []).allSatisfy { add($0, at: inside, to: &look) }
    }
}

private extension CALayer {
    /// A point of the layer around this one, as this one counts. `convert(_:from:)` climbs to the root and back for each layer.
    func inside(_ point: CGPoint) -> CGPoint {
        var turned = CATransform3DGetAffineTransform(transform)
        if turned.a * turned.d != turned.b * turned.c { turned = turned.inverted() }   // else it is scaled to nothing
        let fromAnchor = CGPoint(x: point.x - position.x, y: point.y - position.y).applying(turned)
        return CGPoint(x: fromAnchor.x + bounds.minX + anchorPoint.x * bounds.width,
                       y: fromAnchor.y + bounds.minY + anchorPoint.y * bounds.height)
    }
}
