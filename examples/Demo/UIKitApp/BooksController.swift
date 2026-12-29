import Observation
import UIKit

final class BooksController: UIViewController, UISearchResultsUpdating {
    let store = Store()
    private let table = UITableView(frame: .zero, style: .insetGrouped)
    private let search = UISearchController(searchResultsController: nil)
    private let spinner = UIActivityIndicatorView(style: .medium)
    private let empty = UILabel(), notice = UILabel()
    private var books: [Int: Book] = [:]
    private var showsAuthors = true
    private lazy var source = UITableViewDiffableDataSource<Int, Int>(tableView: table) { [weak self] table, path, id in
        guard let self, let book = books[id] else { return nil }
        let cell = table.dequeueReusableCell(withIdentifier: "book", for: path) as! BookCell
        cell.configure(book, showsAuthors: showsAuthors) { [weak self] in
            guard let self else { return }
            navigationController?.pushViewController(Form.detail(book, store: store), animated: true)
        }
        return cell
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "Books"
        navigationController?.navigationBar.prefersLargeTitles = true
        navigationItem.rightBarButtonItem = UIBarButtonItem(systemItem: .add, primaryAction: UIAction { [weak self] _ in
            guard let self else { return }
            present(UINavigationController(rootViewController: Form.add(store)), animated: true)
        })
        navigationItem.rightBarButtonItem?.accessibilityIdentifier = "add"
        definesPresentationContext = true
        search.obscuresBackgroundDuringPresentation = false
        navigationItem.searchController = search
        navigationItem.preferredSearchBarPlacement = .stacked
        navigationItem.hidesSearchBarWhenScrolling = false

        table.frame = view.bounds
        table.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(table)
        table.register(BookCell.self, forCellReuseIdentifier: "book")
        search.searchResultsUpdater = self
        empty.text = "No books"
        empty.textAlignment = .center
        empty.accessibilityIdentifier = "noBooks"
        notice.accessibilityIdentifier = "notice"
        notice.alpha = 0
        notice.textAlignment = .center
        notice.backgroundColor = .secondarySystemGroupedBackground
        notice.layer.cornerRadius = 22
        notice.clipsToBounds = true
        notice.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(notice)
        NSLayoutConstraint.activate([
            notice.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor, constant: -8),
            notice.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            notice.widthAnchor.constraint(equalTo: view.layoutMarginsGuide.widthAnchor),
            notice.heightAnchor.constraint(equalToConstant: 44)
        ])
        observe()
        Task { [store] in await store.load() }
    }

    private func observe() {
        withObservationTracking {
            let previous = books
            let authorsChanged = showsAuthors != store.showsAuthors
            showsAuthors = store.showsAuthors
            books = Dictionary(uniqueKeysWithValues: store.books.map { ($0.id, $0) })
            updateList(changed: books.keys.filter { authorsChanged || previous[$0] != books[$0] })
            if let text = store.notice { notice.text = text }
            let visible = store.notice != nil
            UIView.animate(withDuration: 0.25) {
                self.notice.alpha = visible ? 1 : 0
                self.table.contentInset.bottom = visible ? 60 : 0
            }
        } onChange: { [weak self] in
            Task { @MainActor in self?.observe() }
        }
    }

    func updateSearchResults(for searchController: UISearchController) { updateList() }

    private func updateList(changed: [Int] = []) {
        let query = search.searchBar.text ?? ""
        let shown = store.books.filter { query.isEmpty || $0.title.localizedCaseInsensitiveContains(query) }
        var snapshot = NSDiffableDataSourceSnapshot<Int, Int>()
        snapshot.appendSections([0])
        snapshot.appendItems(shown.map(\.id))
        let old = source.snapshot()
        snapshot.reconfigureItems(changed.filter { old.indexOfItem($0) != nil && snapshot.indexOfItem($0) != nil })
        source.apply(snapshot, animatingDifferences: true)
        if store.isLoading { spinner.startAnimating() } else { spinner.stopAnimating() }
        table.backgroundView = store.isLoading ? spinner : (shown.isEmpty ? empty : nil)
    }
}

private final class BookCell: UITableViewCell {
    private let button = UIButton(type: .system)

    override init(style: UITableViewCell.CellStyle, reuseIdentifier: String?) {
        super.init(style: style, reuseIdentifier: reuseIdentifier)
        isAccessibilityElement = false
        button.contentHorizontalAlignment = .fill
        button.translatesAutoresizingMaskIntoConstraints = false
        contentView.addSubview(button)
        NSLayoutConstraint.activate([
            button.leadingAnchor.constraint(equalTo: contentView.leadingAnchor),
            button.trailingAnchor.constraint(equalTo: contentView.trailingAnchor),
            button.topAnchor.constraint(equalTo: contentView.topAnchor),
            button.bottomAnchor.constraint(equalTo: contentView.bottomAnchor),
            button.heightAnchor.constraint(greaterThanOrEqualToConstant: 44)
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    func configure(_ book: Book, showsAuthors: Bool, open: @escaping () -> Void) {
        button.addAction(UIAction(identifier: .init("open")) { _ in open() }, for: .primaryActionTriggered)
        var style = UIButton.Configuration.plain()
        style.title = book.title
        style.subtitle = showsAuthors ? book.author : nil
        style.titleAlignment = .leading
        style.baseForegroundColor = .label
        style.image = UIImage(systemName: book.isRead ? "checkmark" : "chevron.right")
        style.imagePlacement = .trailing
        style.imagePadding = 8
        button.configuration = style
        button.accessibilityIdentifier = "book-\(book.id)"
        button.accessibilityLabel = [book.title, style.subtitle, book.isRead ? "Read" : nil].compactMap { $0 }.joined(separator: ", ")
    }
}
