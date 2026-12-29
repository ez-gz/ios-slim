import UIKit

/// Tells the test that something on the screen has changed, so a wait for an element looks again when there is something new
/// to see. A look costs the app itself 30-50 ms, and looking every 0.1 s mostly finds what the look before found. Every
/// layout of a view adds one to a number the test has in its memory too, so neither side asks the other for anything.
/// `IOS_SLIM_CHANGES=audit` finds what this misses (see `ChangeWatch`). `--without waits` leaves it out.
@MainActor
enum Changes {
    static func start() {
        let selector = #selector(UIView.layoutSublayers(of:))
        guard let count = Shared.changes(writable: true),
              let method = Shared.method(UIView.self, NSStringFromSelector(selector), "v24@0:8@16") else { return }
        typealias Layout = @convention(c) (UIView, Selector, CALayer) -> Void
        let original = unsafeBitCast(method_getImplementation(method), to: Layout.self)
        let layout: @convention(block) (UIView, CALayer) -> Void = { view, layer in
            original(view, selector, layer)
            count.pointee &+= 1
        }
        method_setImplementation(method, imp_implementationWithBlock(layout))
        count.pointee &+= 1
    }
}
