import UIKit

/// Puts the app's parts in place. These names are finer than those of `ios-slim test --without`; `PARTS` in ios_slim/xctestrun.py
/// says which belong to which. With `--without all` the library isn't loaded.
@_cdecl("slim_app_start")
public func start() {
    Shared.noteProcess()
    guard Bundle.main.bundlePath.hasSuffix(".app") else { return }   // not an app extension
    MainActor.assumeIsolated {
        if Shared.has("libraries") { Libraries.start() }
        if Shared.has("changes") { Changes.start() }
        if Shared.has("touch") || Shared.has("scroll") { Touches.start() }
        if Shared.has("still") { Stillness.start() }
        if Shared.has("session") { Session.start() }
        if Shared.environment["IOS_SLIM_ANIMATIONS"] == "off" { Animations.turnOff() }
    }
}

/// Every window on screen; an app from before scenes has them only on the application.
@MainActor var visibleWindows: [UIWindow] {
    var windows = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.flatMap(\.windows)
    if windows.isEmpty { windows = UIApplication.shared.value(forKey: "windows") as? [UIWindow] ?? [] }
    return windows.filter { !$0.isHidden }
}
