import XCTest

/// Says when to look again for something that wasn't there: when the app has laid something out since the last look
/// (`Changes` in the app), or after `limit`, for what the app can't see changing (iOS's own alerts, another app).
///
///     var watch = ChangeWatch()
///     while !exists { watch.pause(until: deadline) }
///
/// `IOS_SLIM_CHANGES=audit` looks every 0.1 s and prints "changes audit: MISSED" when something turned up though the app had
/// said nothing changed. Run a suite this way after a new Xcode or iOS. `Waits` and `Labels` use it, so `--without taps` leaves
/// it out.
@MainActor
struct ChangeWatch {
    private static let audits = Shared.environment["IOS_SLIM_CHANGES"] == "audit"
    private static let limit = 0.3
    /// Never sooner than this after a look: a screen being built lays out many times.
    private static let gap = 0.05
    private static let shared = Shared.changes(writable: false)
    private static var count: UInt64 { shared?.pointee ?? 0 }

    /// The count before the look that is next, and before the one that found nothing.
    private var before = Self.count
    private var last: UInt64?

    mutating func pause(until deadline: Date) {
        let start = Date(), end = min(deadline, start.addingTimeInterval(Self.limit))
        if !Self.audits, Self.shared != nil {
            RunLoop.current.run(until: min(end, start.addingTimeInterval(Self.gap)))
            while Self.count == before, Date() < end {
                RunLoop.current.run(until: Date().addingTimeInterval(0.01))
            }
        } else {
            RunLoop.current.run(until: min(end, start.addingTimeInterval(0.1)))
        }
        last = before
        before = Self.count
    }

    /// It's there now.
    func found(_ what: @autoclosure () -> String) {
        guard Self.audits, let last else { return }
        print("changes audit: \(Self.count == last ? "MISSED" : "seen") \(what())")
    }
}
