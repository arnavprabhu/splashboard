import SwiftUI

/// Splashboard menu bar app.
///
/// The status item is created by `AppDelegate` (a plain `NSStatusItem` with an `NSMenu`), not by
/// `MenuBarExtra`: SwiftUI rebuilds its menu on every state change, which closed the "Serving
/// Stats" submenu under the mouse while live metrics arrived. See `NativeStatusMenu`.
@main
struct SplashGUIApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate

    var body: some Scene {
        // The app is a menu bar accessory; its only UI is the status menu, so it declares no
        // scene. The empty `Settings` scene exists only to satisfy the `App` protocol.
        Settings { EmptyView() }
    }
}
