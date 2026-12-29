import UIKit

let uiKitSheets: [Screen] = [
    .uiKit("uikit-actionsheet") {
        ColumnScreen { s in
            s.button("Choose a color") { s in
                let sheet = UIAlertController(title: "Color", message: nil, preferredStyle: .actionSheet)
                for name in ["Red", "Blue"] {
                    sheet.addAction(UIAlertAction(title: name, style: .default) { _ in s.say("chosen: \(name)") })
                }
                sheet.addAction(UIAlertAction(title: "Cancel", style: .cancel))
                sheet.popoverPresentationController?.sourceView = s.column.arrangedSubviews.last
                s.present(sheet, animated: true)
            }
        }
    },
    .uiKit("uikit-alert") {
        ColumnScreen { s in
            s.button("Rename") { s in
                let alert = UIAlertController(title: "New name", message: nil, preferredStyle: .alert)
                alert.addTextField { $0.placeholder = "Name" }
                alert.addAction(UIAlertAction(title: "Cancel", style: .cancel) { _ in s.say("canceled") })
                alert.addAction(UIAlertAction(title: "Save", style: .default) { [weak alert] _ in
                    s.say("renamed: \(alert?.textFields?.first?.text ?? "")")
                })
                s.present(alert, animated: true)
            }
        }
    },
    .uiKit("uikit-two-alerts") {
        ColumnScreen { s in
            func ask(_ title: String, then next: @escaping () -> Void) -> UIAlertController {
                let alert = UIAlertController(title: title, message: nil, preferredStyle: .alert)
                alert.addAction(UIAlertAction(title: "Cancel", style: .cancel))
                alert.addAction(UIAlertAction(title: "Continue", style: .destructive) { _ in next() })
                return alert
            }
            s.button("Delete all") { s in
                s.present(ask("Delete all?") {
                    s.say("asked once")
                    s.present(ask("Really?") { s.say("deleted all") }, animated: true)
                }, animated: true)
            }
        }
    },
    .uiKit("uikit-sheet") {
        ColumnScreen { s in
            s.button("Show details") { s in
                let details = ColumnScreen {
                    $0.result.text = "size: medium"
                    $0.button("Confirm") { $0.dismiss(animated: true) { s.say("confirmed") } }
                }
                details.sheetPresentationController?.detents = [.medium(), .large()]
                details.sheetPresentationController?.prefersGrabberVisible = true
                details.sheetPresentationController?.delegate = s
                s.present(details, animated: true)
            }
        }
    },
    .uiKit("uikit-cover") {
        ColumnScreen { s in
            s.button("Open") { s in
                let cover = ColumnScreen { $0.button("Close") { $0.dismiss(animated: true) { s.say("closed") } } }
                cover.modalPresentationStyle = .fullScreen
                s.present(cover, animated: true)
            }
        }
    },
    .uiKit("uikit-popover") {
        ColumnScreen { s in
            s.button("Style") { s in
                let styles = ColumnScreen { $0.button("Bold") { $0.dismiss(animated: true) { s.say("style: Bold") } } }
                styles.modalPresentationStyle = .popover
                styles.preferredContentSize = CGSize(width: 220, height: 130)
                styles.popoverPresentationController?.sourceView = s.column.arrangedSubviews.last
                styles.popoverPresentationController?.delegate = s
                s.present(styles, animated: true)
            }
        }
    },
    .uiKit("uikit-transition") {
        let transition = CardTransition()
        return ColumnScreen { s in
            s.button("Open card") { s in
                let card = ColumnScreen { $0.button("Buy") { $0.dismiss(animated: true) { s.say("bought") } } }
                card.modalPresentationStyle = .custom
                card.transitioningDelegate = transition
                s.present(card, animated: true)
            }
        }
    },
    .uiKit("uikit-slide-in") {
        ColumnScreen { s in
            s.button("Start") { s in
                let away = CGAffineTransform(translationX: s.view.bounds.width, y: 0)
                let next = s.button("Continue") { s in
                    s.say("continued")
                    let next = s.column.arrangedSubviews.last
                    UIView.animate(withDuration: 0.4) { next?.transform = away } completion: { _ in next?.removeFromSuperview() }
                }
                s.view.layoutIfNeeded()
                next.transform = away
                UIView.animate(withDuration: 0.8, delay: 0, usingSpringWithDamping: 0.6, initialSpringVelocity: 0) {
                    next.transform = .identity
                }
            }
        }
    },
    .uiKit("uikit-toast") {
        ColumnScreen { s in
            s.button("Save") { s in
                guard let next = s.column.arrangedSubviews.last else { return }
                let toast = tile("All saved", .systemGreen)
                toast.alpha = 0
                s.place(toast, [toast.centerYAnchor.constraint(equalTo: next.centerYAnchor),
                                toast.leadingAnchor.constraint(equalTo: next.leadingAnchor),
                                toast.trailingAnchor.constraint(equalTo: next.trailingAnchor)])
                UIView.animate(withDuration: 0.3) { toast.alpha = 1 }
                DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
                    UIView.animate(withDuration: 0.3) { toast.alpha = 0 } completion: { _ in toast.removeFromSuperview() }
                }
                s.say("saved")
            }
            s.button("Next") { $0.say("next") }
        }
    }
]

private final class CardTransition: NSObject, UIViewControllerTransitioningDelegate, UIViewControllerAnimatedTransitioning {
    private var closes = false

    func animationController(forPresented presented: UIViewController, presenting: UIViewController,
                             source: UIViewController) -> UIViewControllerAnimatedTransitioning? {
        closes = false
        return self
    }

    func animationController(forDismissed dismissed: UIViewController) -> UIViewControllerAnimatedTransitioning? {
        closes = true
        return self
    }

    func transitionDuration(using context: UIViewControllerContextTransitioning?) -> TimeInterval { 0.6 }

    func animateTransition(using context: UIViewControllerContextTransitioning) {
        guard let card = context.view(forKey: closes ? .from : .to) else { return context.completeTransition(false) }
        let below = CGAffineTransform(translationX: 0, y: context.containerView.bounds.height), end = closes ? below : .identity
        if !closes {
            card.frame = context.containerView.bounds
            context.containerView.addSubview(card)
            card.transform = below
        }
        let animator = UIViewPropertyAnimator(duration: transitionDuration(using: context), dampingRatio: 0.8) { card.transform = end }
        animator.addCompletion { _ in context.completeTransition(!context.transitionWasCancelled) }
        animator.startAnimation()
    }
}
