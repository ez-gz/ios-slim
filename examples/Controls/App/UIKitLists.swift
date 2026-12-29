import UIKit

let uiKitLists: [Screen] = [
    .uiKit("uikit-swipe") { SwipeScreen() },
    .uiKit("uikit-edit") { EditScreen() },
    .uiKit("uikit-refresh") { RefreshScreen() },
    .uiKit("uikit-search") { SearchScreen() },
    .uiKit("uikit-carousel") { CarouselScreen() },
    .uiKit("uikit-pages") { PagesScreen() },
    .uiKit("uikit-nested") {
        ColumnScreen { s in
            let chips = (1...12).map { n in s.button("Chip \(n)") { $0.say("tapped: Chip \(n)") } }
            let lines = (1...20).map { tile("Line \($0)", .secondarySystemBackground, height: 60) }
            let bottom = s.button("Bottom") { $0.say("tapped: Bottom") }
            s.fillRest(with: scroller(.vertical, [scroller(.horizontal, chips)] + lines + [bottom]))
        }
    }
]

/// A scroll view around a stack.
private func scroller(_ axis: NSLayoutConstraint.Axis, _ views: [UIView]) -> UIScrollView {
    let scroll = UIScrollView(), stack = UIStackView(arrangedSubviews: views)
    stack.axis = axis
    stack.spacing = 12
    stack.translatesAutoresizingMaskIntoConstraints = false
    scroll.addSubview(stack)
    let content = scroll.contentLayoutGuide, frame = scroll.frameLayoutGuide
    NSLayoutConstraint.activate([
        stack.topAnchor.constraint(equalTo: content.topAnchor), stack.bottomAnchor.constraint(equalTo: content.bottomAnchor),
        stack.leadingAnchor.constraint(equalTo: content.leadingAnchor), stack.trailingAnchor.constraint(equalTo: content.trailingAnchor),
        axis == .vertical ? stack.widthAnchor.constraint(equalTo: frame.widthAnchor)
                          : stack.heightAnchor.constraint(equalTo: frame.heightAnchor)
    ])
    return scroll
}

private class TableScreen: ColumnScreen, UITableViewDataSource, UITableViewDelegate {
    var rows = ["Apples", "Bread", "Cheese", "Dates"]
    let table = UITableView()

    override func viewDidLoad() {
        super.viewDidLoad()
        table.register(UITableViewCell.self, forCellReuseIdentifier: "row")
        table.dataSource = self
        table.delegate = self
        fillRest(with: table)
    }

    func remove(at path: IndexPath) {
        say("deleted: \(rows.remove(at: path.row))")
        table.deleteRows(at: [path], with: .automatic)
    }

    func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int { rows.count }

    func tableView(_ tableView: UITableView, cellForRowAt path: IndexPath) -> UITableViewCell {
        let cell = tableView.dequeueReusableCell(withIdentifier: "row", for: path)
        var content = cell.defaultContentConfiguration()
        content.text = rows[path.row]
        cell.contentConfiguration = content
        return cell
    }

    func tableView(_ tableView: UITableView, didSelectRowAt path: IndexPath) {
        tableView.deselectRow(at: path, animated: true)
        say("opened: \(rows[path.row])")
    }
}

private final class SwipeScreen: TableScreen {
    func tableView(_ table: UITableView, trailingSwipeActionsConfigurationForRowAt path: IndexPath) -> UISwipeActionsConfiguration? {
        let delete = UIContextualAction(style: .destructive, title: "Delete") { [weak self] _, _, done in
            self?.remove(at: path)
            done(true)
        }
        return UISwipeActionsConfiguration(actions: [delete, saying("Flag", "flagged", path)])
    }

    func tableView(_ table: UITableView, leadingSwipeActionsConfigurationForRowAt path: IndexPath) -> UISwipeActionsConfiguration? {
        UISwipeActionsConfiguration(actions: [saying("Pin", "pinned", path)])
    }

    private func saying(_ title: String, _ what: String, _ path: IndexPath) -> UIContextualAction {
        UIContextualAction(style: .normal, title: title) { [weak self] _, _, done in
            if let self { say("\(what): \(rows[path.row])") }
            done(true)
        }
    }
}

private final class EditScreen: TableScreen {
    override func viewDidLoad() {
        super.viewDidLoad()
        navigationItem.rightBarButtonItem = editButtonItem
    }

    override func setEditing(_ editing: Bool, animated: Bool) {
        super.setEditing(editing, animated: animated)
        table.setEditing(editing, animated: animated)
    }

    func tableView(_ tableView: UITableView, commit style: UITableViewCell.EditingStyle, forRowAt path: IndexPath) {
        if style == .delete { remove(at: path) }
    }

    func tableView(_ tableView: UITableView, moveRowAt from: IndexPath, to: IndexPath) {
        let row = rows.remove(at: from.row)
        rows.insert(row, at: to.row)
        say("moved: \(row)")
    }
}

private final class RefreshScreen: TableScreen {
    override func viewDidLoad() {
        super.viewDidLoad()
        table.refreshControl = UIRefreshControl(frame: .zero, primaryAction: UIAction { [weak self] _ in
            // This starts while the finger still pulls. With 1 s the table was just settling, and the app never went idle.
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) { self?.loaded() }
        })
    }

    private func loaded() {
        rows.insert("News \(rows.count - 3)", at: 0)
        table.reloadData()
        table.refreshControl?.endRefreshing()
        say("refreshed")
    }
}

private final class SearchScreen: TableScreen, UISearchResultsUpdating, UISearchBarDelegate {
    private let all = [("Pear", "Fruit"), ("Banana", "Fruit"), ("Carrot", "Vegetables"), ("Parsnip", "Vegetables")]
    private let search = UISearchController(searchResultsController: nil)

    override func viewDidLoad() {
        super.viewDidLoad()
        rows = all.map(\.0)
        search.obscuresBackgroundDuringPresentation = false
        search.searchBar.scopeButtonTitles = ["All", "Fruit", "Vegetables"]
        search.searchResultsUpdater = self
        search.searchBar.delegate = self
        navigationItem.searchController = search
        navigationItem.preferredSearchBarPlacement = .stacked
        navigationItem.hidesSearchBarWhenScrolling = false
        definesPresentationContext = true
    }

    func searchBar(_ searchBar: UISearchBar, selectedScopeButtonIndexDidChange scope: Int) { updateSearchResults(for: search) }

    func updateSearchResults(for search: UISearchController) {
        let text = search.searchBar.text ?? "", scope = search.searchBar.selectedScopeButtonIndex
        rows = all.filter { name, kind in
            (text.isEmpty || name.localizedCaseInsensitiveContains(text))
                && (scope == 0 || kind == search.searchBar.scopeButtonTitles?[scope])
        }.map(\.0)
        table.reloadData()
    }
}

private final class CarouselScreen: ColumnScreen, UICollectionViewDataSource, UICollectionViewDelegate {
    override func viewDidLoad() {
        super.viewDidLoad()
        let layout = UICollectionViewFlowLayout()
        layout.scrollDirection = .horizontal
        layout.itemSize = CGSize(width: 120, height: 120)
        let strip = UICollectionView(frame: .zero, collectionViewLayout: layout)
        strip.register(UICollectionViewCell.self, forCellWithReuseIdentifier: "item")
        strip.dataSource = self
        strip.delegate = self
        strip.accessibilityIdentifier = "strip"
        strip.heightAnchor.constraint(equalToConstant: 140).isActive = true
        column.addArrangedSubview(strip)
    }

    func collectionView(_ collectionView: UICollectionView, numberOfItemsInSection section: Int) -> Int { 40 }

    func collectionView(_ collectionView: UICollectionView, cellForItemAt path: IndexPath) -> UICollectionViewCell {
        let cell = collectionView.dequeueReusableCell(withReuseIdentifier: "item", for: path)
        var content = UIListContentConfiguration.cell()
        content.text = "Item \(path.item + 1)"
        cell.contentConfiguration = content
        cell.backgroundColor = .systemTeal
        return cell
    }

    func collectionView(_ collectionView: UICollectionView, didSelectItemAt path: IndexPath) { say("opened: Item \(path.item + 1)") }
}

private final class PagesScreen: ColumnScreen, UIPageViewControllerDataSource, UIPageViewControllerDelegate {
    private let pager = UIPageViewController(transitionStyle: .scroll, navigationOrientation: .horizontal)
    private let pages = (1...3).map { n in
        ColumnScreen { s in
            s.result.text = "Page \(n)"
            s.view.backgroundColor = .systemTeal
        }
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        pager.dataSource = self
        pager.delegate = self
        pager.setViewControllers([pages[0]], direction: .forward, animated: false)
        pager.view.backgroundColor = .systemTeal
        addChild(pager)
        fillRest(with: pager.view)
        pager.didMove(toParent: self)
    }

    private func page(_ step: Int, from page: UIViewController) -> UIViewController? {
        guard let index = pages.firstIndex(where: { $0 === page }), pages.indices.contains(index + step) else { return nil }
        return pages[index + step]
    }

    func pageViewController(_ pager: UIPageViewController, viewControllerBefore page: UIViewController) -> UIViewController? {
        self.page(-1, from: page)
    }
    func pageViewController(_ pager: UIPageViewController, viewControllerAfter page: UIViewController) -> UIViewController? {
        self.page(1, from: page)
    }
    func presentationCount(for pager: UIPageViewController) -> Int { pages.count }
    func presentationIndex(for pager: UIPageViewController) -> Int { pages.firstIndex { $0 === pager.viewControllers?.first } ?? 0 }

    func pageViewController(_ pager: UIPageViewController, didFinishAnimating finished: Bool,
                            previousViewControllers: [UIViewController], transitionCompleted completed: Bool) {
        if completed { say("page: \(presentationIndex(for: pager) + 1)") }
    }
}
