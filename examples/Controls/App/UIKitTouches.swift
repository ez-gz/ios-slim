import UIKit

let uiKitTouches: [Screen] = [
    .uiKit("uikit-context-menu") { ContextMenuScreen() },
    .uiKit("uikit-custom-control") {
        ColumnScreen { s in s.add(LikeControl()) { $0.say($1.wasHeld ? "loved" : "liked") } }
    },
    .uiKit("uikit-pan") { PanScreen() },
    .uiKit("uikit-double-tap") { DoubleTapScreen() },
    .uiKit("uikit-pinch") { PinchScreen() }
]

private final class ContextMenuScreen: ColumnScreen, UIContextMenuInteractionDelegate {
    override func viewDidLoad() {
        super.viewDidLoad()
        let photo = tile("Photo", .systemYellow)
        photo.addInteraction(UIContextMenuInteraction(delegate: self))
        column.addArrangedSubview(photo)
    }

    func contextMenuInteraction(_ interaction: UIContextMenuInteraction,
                                configurationForMenuAtLocation location: CGPoint) -> UIContextMenuConfiguration? {
        UIContextMenuConfiguration(actionProvider: { [weak self] _ in
            UIMenu(children: ["Favorite", "Share"].compactMap { name in self?.action(name) { $0.say("did: \(name)") } })
        })
    }
}

/// Handles its touches itself, and tells a long one from a short one.
private final class LikeControl: UIControl {
    private(set) var wasHeld = false
    private var began: TimeInterval = 0

    override init(frame: CGRect) {
        super.init(frame: frame)
        backgroundColor = .systemPink
        isAccessibilityElement = true
        accessibilityLabel = "Like"
        accessibilityTraits = .button
        heightAnchor.constraint(equalToConstant: 80).isActive = true
    }

    required init?(coder: NSCoder) { fatalError() }

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        began = event?.timestamp ?? 0
        alpha = 0.5
    }

    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) {
        alpha = 1
        wasHeld = (event?.timestamp ?? 0) - began > 0.8
        if let touch = touches.first, bounds.contains(touch.location(in: self)) { sendActions(for: .valueChanged) }
    }

    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) { alpha = 1 }
}

private final class PanScreen: ColumnScreen {
    private let ball = tile("Ball", .systemOrange), basket = tile("Basket", .systemBrown)

    override func viewDidLoad() {
        super.viewDidLoad()
        let row = UIStackView(arrangedSubviews: [ball, basket])
        row.distribution = .equalSpacing
        for tile in [ball, basket] { tile.widthAnchor.constraint(equalToConstant: 80).isActive = true }
        ball.addGestureRecognizer(UIPanGestureRecognizer(target: self, action: #selector(moved)))
        column.addArrangedSubview(row)
    }

    @objc private func moved(_ pan: UIPanGestureRecognizer) {
        let by = pan.translation(in: view)
        ball.transform = CGAffineTransform(translationX: by.x, y: by.y)
        guard pan.state == .ended else { return }
        say(basket.bounds.contains(pan.location(in: basket)) ? "in the basket" : "missed")
        UIView.animate(withDuration: 0.6, delay: 0, usingSpringWithDamping: 0.6, initialSpringVelocity: 0) {
            self.ball.transform = .identity
        }
    }
}

private final class DoubleTapScreen: ColumnScreen {
    override func viewDidLoad() {
        super.viewDidLoad()
        let photo = tile("Photo", .systemYellow)
        let double = UITapGestureRecognizer(target: self, action: #selector(zoomed))
        let single = UITapGestureRecognizer(target: self, action: #selector(opened))
        double.numberOfTapsRequired = 2
        single.require(toFail: double)
        for tap in [double, single] { photo.addGestureRecognizer(tap) }
        column.addArrangedSubview(photo)
    }

    @objc private func zoomed() { say("zoomed") }
    @objc private func opened() { say("opened") }
}

private final class PinchScreen: ColumnScreen {
    private let map = tile("Map", .systemGreen, height: 300)

    override func viewDidLoad() {
        super.viewDidLoad()
        map.addGestureRecognizer(UIPinchGestureRecognizer(target: self, action: #selector(pinched)))
        column.addArrangedSubview(map)
    }

    @objc private func pinched(_ pinch: UIPinchGestureRecognizer) {
        if pinch.state == .ended { say(pinch.scale > 1 ? "bigger" : "smaller") }
    }
}
