import UIKit

final class Form: UIViewController {
    private convenience init(_ title: String, _ rows: UIView...) {
        self.init()
        self.title = title
        view.backgroundColor = .systemGroupedBackground
        let stack = UIStackView(arrangedSubviews: rows)
        stack.axis = .vertical
        stack.isLayoutMarginsRelativeArrangement = true
        stack.directionalLayoutMargins = .init(top: 4, leading: 16, bottom: 4, trailing: 16)
        stack.backgroundColor = .secondarySystemGroupedBackground
        stack.layer.cornerRadius = 12
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        for row in rows { row.heightAnchor.constraint(greaterThanOrEqualToConstant: 44).isActive = true }
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 20),
            stack.leadingAnchor.constraint(equalTo: view.layoutMarginsGuide.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: view.layoutMarginsGuide.trailingAnchor)
        ])
    }

    static func add(_ store: Store) -> Form {
        let title = UITextField(), author = UITextField()
        title.placeholder = "Title"; title.accessibilityIdentifier = "title"
        author.placeholder = "Author"; author.accessibilityIdentifier = "author"
        let form = Form("New book", title, author)
        form.navigationItem.leftBarButtonItem = UIBarButtonItem(systemItem: .cancel, primaryAction: UIAction { [weak form] _ in
            form?.dismiss(animated: true)
        })
        let save = UIBarButtonItem(systemItem: .save, primaryAction: UIAction { [weak form] _ in
            guard let name = title.text, !name.isEmpty else { return }
            form?.navigationItem.rightBarButtonItem?.isEnabled = false
            Task { [writer = author.text ?? ""] in await store.add(name, by: writer) }
            form?.dismiss(animated: true)
        })
        save.isEnabled = false
        let validate = UIAction { [weak save, weak title] _ in save?.isEnabled = !(title?.text ?? "").isEmpty }
        title.addAction(validate, for: .editingChanged)
        form.navigationItem.rightBarButtonItem = save
        return form
    }

    static func detail(_ book: Book, store: Store) -> Form {
        let author = UILabel()
        author.text = "Author: \(book.author)"
        let toggle = UIButton(type: .system), remove = UIButton(type: .system)
        let form = Form(book.title, author, toggle, remove)
        toggle.accessibilityIdentifier = "toggleRead"
        func update(_ button: UIButton?) {
            let read = store.books.first { $0.id == book.id }?.isRead == true
            button?.setTitle(read ? "Mark as unread" : "Mark as read", for: .normal)
        }
        update(toggle)
        let mark = UIAction { [weak toggle] _ in store.toggleRead(book); update(toggle) }
        toggle.addAction(mark, for: .primaryActionTriggered)
        remove.setTitle("Remove", for: .normal)
        remove.tintColor = .systemRed
        remove.accessibilityIdentifier = "remove"
        remove.addAction(UIAction { [weak form] _ in
            let alert = UIAlertController(title: "Remove this book?", message: nil, preferredStyle: .alert)
            alert.addAction(UIAlertAction(title: "Remove it", style: .destructive) { [weak form] _ in
                form?.navigationController?.popViewController(animated: true)
                store.remove(book)
            })
            alert.addAction(UIAlertAction(title: "Keep it", style: .cancel))
            form?.present(alert, animated: true)
        }, for: .primaryActionTriggered)
        return form
    }

    static func settings(_ store: Store) -> Form {
        let label = UILabel(), toggle = UISwitch()
        label.text = "Show authors"
        toggle.accessibilityLabel = label.text
        toggle.accessibilityIdentifier = "showAuthors"
        toggle.isOn = store.showsAuthors
        toggle.addAction(UIAction { [weak toggle] _ in store.showsAuthors = toggle?.isOn == true }, for: .valueChanged)
        let row = UIStackView(arrangedSubviews: [label, toggle])
        row.alignment = .center
        let about = UIButton(type: .system)
        let form = Form("Settings", row, about)
        about.setTitle("About", for: .normal)
        about.accessibilityIdentifier = "about"
        about.addAction(UIAction { [weak form] _ in
            let version = UILabel()
            version.text = "Demo 1.0"; version.accessibilityIdentifier = "version"
            version.textAlignment = .center
            form?.navigationController?.pushViewController(Form("About", version), animated: true)
        }, for: .primaryActionTriggered)
        return form
    }
}
