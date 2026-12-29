import UIKit

/// UIKit's animations are off, except while a finger moves a slider and for 1 s after: on iOS 27 one says that the finger has let go
/// (`onEditingChanged`, or `.valueChanged` if it isn't continuous) at the end of an animation, and without it never. 0.1 s was too short.
@MainActor
enum Animations {
    private static var drags = 0, sliding = false

    static func turnOff() {
        UIView.setAnimationsEnabled(false)
        guard let method = Shared.method(UIApplication.self, "sendEvent:", "v24@0:8@16") else { return }
        typealias Send = @convention(c) (UIApplication, Selector, UIEvent) -> Void
        let original = unsafeBitCast(method_getImplementation(method), to: Send.self)
        let send: @convention(block) (UIApplication, UIEvent) -> Void = { app, event in
            let touches = event.type == .touches ? event.allTouches ?? [] : []
            if touches.contains(where: { $0.phase == .began && isOnSlider($0) }) {
                (drags, sliding) = (drags + 1, true)
                UIView.setAnimationsEnabled(true)
            }
            original(app, #selector(UIApplication.sendEvent(_:)), event)
            guard sliding, !touches.isEmpty, touches.allSatisfy({ $0.phase == .ended || $0.phase == .cancelled }) else { return }
            sliding = false
            let drag = drags
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { if drag == drags { UIView.setAnimationsEnabled(false) } }
        }
        method_setImplementation(method, imp_implementationWithBlock(send))
    }

    private static func isOnSlider(_ touch: UITouch) -> Bool {
        sequence(first: touch.view as UIResponder?, next: { $0?.next }).contains { $0 is UISlider }
    }
}
