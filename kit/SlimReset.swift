import SwiftUI

/// Copy this file into your app. It lets the next UI test start the app over without launching it again, which saves most of
/// a launch, about five seconds a test.
///
/// Put it on your root view, and bring everything your app keeps in memory or on disk back to what a fresh install has:
///
///     WindowGroup {
///         RootView()
///             .slimResets { store.reset() }
///     }
///
/// The root view starts over afterwards: `@State` is fresh and `.task` runs again. What you passed into the root view, such as a
/// store, is the same object as before, so `reset` has to bring it back itself. `ProcessInfo.processInfo.arguments`,
/// `.environment` and `UserDefaults`' launch arguments already hold the new test's values when `reset` is called.
///
/// It does nothing unless ios-slim runs the test, and isn't in release builds. For UIKit, use `SlimReset.listen` from your
/// scene delegate. While a second window is open, on an iPad, the next test launches the app for real.
public extension View {
    func slimResets(_ reset: @escaping @MainActor () async -> Void) -> some View {
        #if DEBUG
        modifier(SlimReset.Modifier(reset: reset))
        #else
        self
        #endif
    }
}

#if DEBUG
@MainActor
public enum SlimReset {
    private static var observer: NSObjectProtocol?
    private static var appeared: CheckedContinuation<Void, Never>?

    /// Calls `reset` for each new test, and tells the test to go on when it returns.
    public static func listen(_ reset: @escaping @MainActor () async -> Void) {
        // `reset` isn't Sendable to Swift 5, which would warn about it in a project with complete concurrency checking.
        let perform: @MainActor @Sendable () async -> Void = { await reset() }
        if let observer { NotificationCenter.default.removeObserver(observer) }
        observer = NotificationCenter.default.addObserver(forName: .init("ios-slim.reset"), object: nil, queue: .main) { note in
            guard let object = note.userInfo?["done"] else { return }
            let done = unsafeBitCast(object as AnyObject, to: (@convention(block) () -> Void).self)
            Task { @MainActor in
                await perform()
                done()
            }
        }
        NotificationCenter.default.post(name: .init("ios-slim.can-reset"), object: nil)
    }

    struct Modifier: ViewModifier {
        let reset: @MainActor () async -> Void
        @State private var round = 0

        func body(content: Content) -> some View {
            // `onAppear` goes inside `id`: it is the new screen that has to appear.
            content.onAppear {
                appeared?.resume()   // the test goes on now, not when the new screen was asked for
                appeared = nil
                guard round == 0 else { return }
                SlimReset.listen {
                    await reset()
                    await withCheckedContinuation {
                        appeared = $0
                        round += 1
                    }
                }
            }
            .id(round)
        }
    }
}
#endif
