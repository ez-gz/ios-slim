import XCTest

/// The runner is an app too, one with nothing on its screen, yet UIKit gets it ready for VoiceOver before the first test. The app
/// under test keeps its own: that is how XCTest reads the screen.
@MainActor
private func skipAccessibility() {
    guard let method = Shared.method(UIApplication.self, "_accessibilityInit", "v16@0:8") else { return }
    let nothing: @convention(block) (UIApplication) -> Void = { _ in }
    method_setImplementation(method, imp_implementationWithBlock(nothing))
}

@_cdecl("slim_runner_start")
public func start() {
    MainActor.assumeIsolated {
        if Shared.has("start") { skipAccessibility() }
        if Shared.has("changes") { Waits.install() }
        if Shared.has("first") { Waits.useFirstMatch() }
        if Shared.has("still") { Taps.settleFirst() }
        if Shared.has("still") { Labels.install() }
        if Shared.has("touch") { Taps.endEarly() }
        if Shared.has("covered") { Taps.waitUntilUncovered() }
        if Shared.has("session") { Session.install() }
        if Shared.environment["IOS_SLIM_ANIMATIONS"] == "off", Shared.has("idle") { Waits.skipAnimationsIdle() }
        Suites.install()
        if Shared.environment["IOS_SLIM_COSTS"] == "1" { Costs.install() }
        print("ios-slim: loaded into the test runner")
    }
}
