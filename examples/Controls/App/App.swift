import SwiftUI
import UIKit

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    func application(_ application: UIApplication, configurationForConnecting session: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let configuration = UISceneConfiguration(name: nil, sessionRole: session.role)
        configuration.delegateClass = SceneDelegate.self
        return configuration
    }
}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        let name = UserDefaults.standard.string(forKey: "screen")
        let screen = Catalog.sections.flatMap(\.screens).first { $0.name == name }
        window = UIWindow(windowScene: scene)
        window?.rootViewController = screen?.open() ?? UINavigationController(rootViewController: Catalog(style: .insetGrouped))
        window?.makeKeyAndVisible()
    }
}

struct Screen {
    let name: String
    let open: () -> UIViewController

    static func uiKit(_ name: String, _ make: @escaping () -> UIViewController) -> Screen {
        Screen(name: name) {
            let screen = make()
            screen.title = name
            return screen is UITabBarController ? screen : UINavigationController(rootViewController: screen)
        }
    }

    static func swiftUI(_ name: String, _ make: @escaping (Log) -> some View) -> Screen {
        Screen(name: name) {
            let log = Log()
            return UIHostingController(rootView: Page(log: log, content: make(log)))
        }
    }
}

/// Every screen. `-screen NAME` opens one directly; from here each comes as a sheet, so a swipe down closes any of them.
final class Catalog: UITableViewController {
    static let sections: [(title: String, screens: [Screen])] = [
        ("UIKit", uiKitControls + uiKitLists + uiKitSheets + uiKitTouches),
        ("SwiftUI", swiftUIControls + swiftUILists + swiftUISheets + swiftUITouches)
    ]

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "Controls"
        tableView.register(UITableViewCell.self, forCellReuseIdentifier: "screen")
    }

    override func numberOfSections(in tableView: UITableView) -> Int { Self.sections.count }
    override func tableView(_ tableView: UITableView, titleForHeaderInSection section: Int) -> String? { Self.sections[section].title }
    override func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int { Self.sections[section].screens.count }

    override func tableView(_ tableView: UITableView, cellForRowAt path: IndexPath) -> UITableViewCell {
        let cell = tableView.dequeueReusableCell(withIdentifier: "screen", for: path)
        var content = cell.defaultContentConfiguration()
        content.text = Self.sections[path.section].screens[path.row].name
        cell.contentConfiguration = content
        return cell
    }

    override func tableView(_ tableView: UITableView, didSelectRowAt path: IndexPath) {
        tableView.deselectRow(at: path, animated: true)
        present(Self.sections[path.section].screens[path.row].open(), animated: true)
    }
}
