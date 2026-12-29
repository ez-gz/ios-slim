import UIKit

/// A column of controls under a label that says what happened last, and how many things have happened: "chosen: Red #1".
class ColumnScreen: UIViewController {
    let result = UILabel(), column = UIStackView()
    private var count = 0
    private let fill: (ColumnScreen) -> Void

    init(_ fill: @escaping (ColumnScreen) -> Void = { _ in }) {
        self.fill = fill
        super.init(nibName: nil, bundle: nil)
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        result.text = "nothing yet"
        column.axis = .vertical
        column.spacing = 16
        column.addArrangedSubview(result)
        place(column, [
            column.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 16),
            column.leadingAnchor.constraint(equalTo: view.layoutMarginsGuide.leadingAnchor),
            column.trailingAnchor.constraint(equalTo: view.layoutMarginsGuide.trailingAnchor)
        ])
        fill(self)
    }

    func say(_ what: String) {
        count += 1
        result.text = "\(what) #\(count)"
    }

    func action(_ title: String, _ run: @escaping (ColumnScreen) -> Void) -> UIAction {
        UIAction(title: title) { [weak self] _ in self.map(run) }
    }

    @discardableResult
    func button(_ title: String, _ run: @escaping (ColumnScreen) -> Void) -> UIButton {
        let button = UIButton(configuration: .bordered(), primaryAction: action(title, run))
        column.addArrangedSubview(button)
        return button
    }

    func add<Control: UIControl>(_ control: Control, _ changed: @escaping (ColumnScreen, Control) -> Void) {
        control.addAction(UIAction { [weak self, weak control] _ in
            if let self, let control { changed(self, control) }
        }, for: .valueChanged)
        column.addArrangedSubview(control)
    }

    func field(_ placeholder: String) -> UITextField {
        let field = UITextField()
        field.placeholder = placeholder
        field.borderStyle = .roundedRect
        column.addArrangedSubview(field)
        return field
    }

    func place(_ child: UIView, _ constraints: [NSLayoutConstraint]) {
        child.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(child)
        NSLayoutConstraint.activate(constraints)
    }

    /// Gives a list, or anything that scrolls, the screen below the column.
    func fillRest(with child: UIView) {
        place(child, [
            child.topAnchor.constraint(equalTo: column.bottomAnchor, constant: 16),
            child.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            child.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            child.trailingAnchor.constraint(equalTo: view.trailingAnchor)
        ])
    }
}

extension ColumnScreen: UISheetPresentationControllerDelegate, UIPopoverPresentationControllerDelegate {
    func adaptivePresentationStyle(for controller: UIPresentationController,
                                   traitCollection: UITraitCollection) -> UIModalPresentationStyle { .none }

    func sheetPresentationControllerDidChangeSelectedDetentIdentifier(_ sheet: UISheetPresentationController) {
        (sheet.presentedViewController as? ColumnScreen)?.say(sheet.selectedDetentIdentifier == .large ? "size: large" : "size: medium")
    }

    func presentationControllerDidDismiss(_ controller: UIPresentationController) { say("swiped away") }
}

/// A label that can be touched.
func tile(_ text: String, _ color: UIColor, height: CGFloat = 80) -> UILabel {
    let tile = UILabel()
    tile.text = text
    tile.textAlignment = .center
    tile.backgroundColor = color
    tile.isUserInteractionEnabled = true
    tile.heightAnchor.constraint(equalToConstant: height).isActive = true
    return tile
}
