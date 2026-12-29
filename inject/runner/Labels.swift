import XCTest

/// An item of a menu that is opening has its identifier 0.1-0.2 s before its label, so a test that finds it by the one reads
/// "" for the other. A button that has an identifier and no label is therefore looked at again while the screen is still
/// changing, for 0.5 s at most. Some buttons really have none: each identifier costs that only once. `--without taps` leaves it
/// out.
@MainActor
enum Labels {
    private static var bare: Set<String> = []   // identifiers of buttons that really have no label
    private static let changes = Shared.changes(writable: false)
    private static let audits = Shared.environment["IOS_SLIM_CHANGES"] == "audit"

    /// Before `Costs.install()`, which wraps the same getter: it then times this as part of reading a label.
    static func install() {
        guard let method = Shared.method(XCUIElement.self, "label", "@16@0:8") else { return }
        typealias Read = @convention(c) (AnyObject, Selector) -> NSString?   // nil if the element is gone and failures don't end the test
        let original = unsafeBitCast(method_getImplementation(method), to: Read.self)
        let read: @convention(block) (XCUIElement) -> NSString = { element in
            let label = original(element, NSSelectorFromString("label"))
            if let label, label.length > 0 { return label }
            guard Thread.isMainThread else { return "" }
            return MainActor.assumeIsolated { again(element) } as NSString
        }
        method_setImplementation(method, imp_implementationWithBlock(read))
    }

    /// Each round is one look. A snapshot of an element that has gone throws, where reading its label would fail the test.
    private static func again(_ element: XCUIElement) -> String {
        let deadline = Date().addingTimeInterval(0.5)
        var watch = ChangeWatch(), before = changes?.pointee, moved = true
        while let now = try? element.snapshot() {
            let mayGetOne = now.elementType == .button && !now.identifier.isEmpty && !bare.contains(now.identifier)
            guard mayGetOne else { break }
            if !now.label.isEmpty { watch.found("the label of \(element)"); return now.label }
            guard moved || audits, Date() < deadline else { bare.insert(now.identifier); break }
            watch.pause(until: deadline)
            moved = changes?.pointee != before
            before = changes?.pointee
        }
        return ""
    }
}
