import notify
import UIKit

/// Tells the test when the screen has stopped moving. A tap on something still sliding into place is dropped, so a careful
/// test pauses before each tap though nearly every screen is still by then. The test asks (`still.request` and a Darwin
/// notification) and taps at the answer (`still.ack`), or after 0.3 s if none comes: a spinner never stops. A sheet, a push
/// or the keyboard does stop, so while one is on its way the answer is "moving", and the test waits for that to end.
///
/// Still means: for three frames running, no view has moved or resized by a point, come, gone or been hidden, no controller
/// is being presented, dismissed or pushed, no list is coasting (a tap on one only stops it), and the keyboard isn't on its
/// way in or out. Less than a point doesn't count, nor a hundredth of a fade: the end of a spring goes on unseen for half a
/// second. `--without taps` leaves it out.
@MainActor
final class Stillness: NSObject {
    private static let shared = Stillness()
    private static let framesNeeded = 3
    private var token: Int32 = 0
    private var link: CADisplayLink?
    /// The test's question, when it came, and the last answer to it.
    private var request = "", asked = 0.0, answered = ""
    /// The last frame's `signature`, and how many frames before it had the same.
    private var last: Int?, same = 0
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
        guard link == nil else { return }
        link = CADisplayLink(target: self, selector: #selector(frame))
        link?.add(to: .main, forMode: .common)
    }

    @objc private func frame() {
        let now = signature()
        same = now != nil && now == last ? same + 1 : 0
        last = now
        let still = same >= Self.framesNeeded - 1
        if still { answer("still") } else if now == nil { answer("moving") }
        // The test has stopped listening by now; don't measure every frame for the rest of the run.
        guard still || CACurrentMediaTime() - asked > 2 else { return }
        link?.invalidate()
        link = nil
    }

    private func answer(_ state: String) {
        guard state != answered else { return }
        answered = state
        Shared.write("\(request) \(state)", to: "still.ack")
    }

    /// Where everything on screen is drawn this frame, or nil while something is known to be on its way.
    private func signature() -> Int? {
        let windows = visibleWindows
        guard !keyboardMoving, !windows.isEmpty else { return nil }
        var hasher = Hasher()
        for window in windows {
            if let root = window.rootViewController, moving(root) { return nil }
            guard add(window.layer, to: &hasher) else { return nil }
        }
        return hasher.finalize()
    }

    private func moving(_ controller: UIViewController) -> Bool {
        let itself = controller.transitionCoordinator != nil || controller.isBeingPresented || controller.isBeingDismissed
        return itself || controller.presentedViewController.map(moving) == true || controller.children.contains(where: moving)
    }

    /// Adds where each layer is drawn (m41, m42: its shift; m11: its scale). False when one is a list that is still coasting.
    private func add(_ layer: CALayer, to hasher: inout Hasher) -> Bool {
        if let scroll = layer.delegate as? UIScrollView, scroll.isDecelerating || scroll.isDragging { return false }
        let drawn = layer.presentation() ?? layer
        hasher.combine(ObjectIdentifier(layer))
        for value in [drawn.position.x, drawn.position.y, drawn.bounds.origin.x, drawn.bounds.origin.y,
                      drawn.bounds.width, drawn.bounds.height, drawn.transform.m41, drawn.transform.m42] {
            hasher.combine(value.rounded())
        }
        hasher.combine((drawn.transform.m11 * 100).rounded())
        hasher.combine((drawn.opacity * 100).rounded())
        guard !layer.isHidden else { return true }
        return (layer.sublayers ?? []).allSatisfy { add($0, to: &hasher) }
    }
}
