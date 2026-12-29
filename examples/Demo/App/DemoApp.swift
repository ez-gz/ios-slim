import SwiftUI

@main
struct DemoApp: App {
    @State private var store = Store()

    var body: some Scene {
        WindowGroup {
            RootView().environment(store)
                .slimResets { store.apply(ProcessInfo.processInfo.arguments) }
        }
    }
}

struct RootView: View {
    var body: some View {
        TabView {
            BooksView().tabItem { Label("Books", systemImage: "book") }
            SettingsView().tabItem { Label("Settings", systemImage: "gear") }
        }
    }
}
