import XCTest

/// The runner is an app too, one with nothing on its screen, yet UIKit gets it ready for VoiceOver before the first test. The app
/// under test keeps its own: that is how XCTest reads the screen.
@MainActor
private func skipAccessibility() {
    guard let method = Shared.method(UIApplication.self, "_accessibilityInit", "v16@0:8") else { return }
    let nothing: @convention(block) (UIApplication) -> Void = { _ in }
    method_setImplementation(method, imp_implementationWithBlock(nothing))
}

/// Puts the test runner's parts in place. inject/app/Start.swift says what their names are; "start" belongs to `--without speed`.
@_cdecl("slim_runner_start")
public func start() {
    MainActor.assumeIsolated {
        if Shared.has("start") { skipAccessibility() }
        // A fast wait returns while its button may still be sliding in. Without the pause before the next tap that tap is lost, so
        // if there can be no pause, the waits stay XCTest's.
        if Shared.has("still"), Taps.settleFirst(), Shared.has("changes") { Waits.install() }
        if Shared.has("first") { Waits.useFirstMatch() }
        if Shared.has("still") { Labels.install() }
        if Shared.has("touch") { Taps.endEarly() }
        if Shared.has("covered") { Taps.waitUntilUncovered() }
        if Shared.has("session") { Session.install() }
        if Shared.environment["IOS_SLIM_ANIMATIONS"] == "off", Shared.has("idle") { Waits.skipAnimationsIdle() }
        Suites.install()
        if Shared.has("crashes") { Crashes.ignoreOtherSimulators() }
        if Shared.environment["IOS_SLIM_COSTS"] == "1" { Costs.install() }
        print("ios-slim: loaded into the test runner")
    }
}
