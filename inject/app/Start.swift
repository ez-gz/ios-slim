import UIKit

@_cdecl("slim_app_start")
public func start() {
    guard Bundle.main.bundlePath.hasSuffix(".app") else { return }   // not an app extension
    MainActor.assumeIsolated {
        if Shared.has("libraries") { Libraries.start() }
        if Shared.has("changes") { Changes.start() }
        if Shared.has("touch") || Shared.has("scroll") { Touches.start() }
        if Shared.has("still") { Stillness.start() }
        if Shared.has("session") { Session.start() }
        if Shared.environment["IOS_SLIM_ANIMATIONS"] == "off" { UIView.setAnimationsEnabled(false) }
    }
}

/// Every window on screen; an app from before scenes has them only on the application.
@MainActor var visibleWindows: [UIWindow] {
    let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.flatMap(\.windows)
    let all = scenes.isEmpty ? UIApplication.shared.value(forKey: "windows") as? [UIWindow] ?? [] : scenes
    return all.filter { !$0.isHidden }
}
