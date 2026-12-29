import UIKit

let uiKitControls: [Screen] = [
    .uiKit("uikit-menu") {
        ColumnScreen { s in
            let pick = { (name: String) in s.action(name) { $0.say("picked: \(name)") } }
            let share = UIMenu(title: "Share", children: [pick("Mail"), pick("Message")])
            let actions = s.button("Actions") { _ in }
            actions.menu = UIMenu(children: [pick("Copy"), pick("Move"), share])
            actions.showsMenuAsPrimaryAction = true
            s.navigationItem.rightBarButtonItem = UIBarButtonItem(title: "Sort", menu: UIMenu(children: [pick("Name"), pick("Date")]))
        }
    },
    .uiKit("uikit-segmented") {
        ColumnScreen { s in
            let segments = UISegmentedControl(items: ["Day", "Week", "Month"])
            segments.selectedSegmentIndex = 0
            s.add(segments) { $0.say("shown: \($1.titleForSegment(at: $1.selectedSegmentIndex) ?? "")") }
        }
    },
    .uiKit("uikit-slider") {
        ColumnScreen { s in
            let slider = UISlider()
            slider.isContinuous = false
            s.add(slider) { $0.say($1.value > 0.5 ? "volume: loud" : "volume: quiet") }
        }
    },
    .uiKit("uikit-stepper") {
        ColumnScreen { s in
            s.column.alignment = .leading // Stretched, it says that its buttons are where nothing is drawn.
            s.add(UIStepper()) { $0.say("tickets: \(Int($1.value))") }
        }
    },
    .uiKit("uikit-picker") { WheelScreen() },
    .uiKit("uikit-date") {
        ColumnScreen { s in
            s.column.alignment = .leading
            let picker = UIDatePicker()
            picker.datePickerMode = .date
            picker.preferredDatePickerStyle = .compact
            picker.locale = Locale(identifier: "en_US")
            picker.date = Calendar.current.date(from: DateComponents(year: 2026, month: 3, day: 10)) ?? .now
            s.add(picker) { $0.say("day: \(Calendar.current.component(.day, from: $1.date))") }
        }
    },
    .uiKit("uikit-keyboard") {
        ColumnScreen { s in
            let field = s.field("Message"), bar = UIToolbar(frame: CGRect(x: 0, y: 0, width: 320, height: 44))
            bar.items = [.flexibleSpace(), UIBarButtonItem(systemItem: .done, primaryAction: s.action("Done") {
                $0.view.endEditing(true)
                $0.say("done typing")
            })]
            field.inputAccessoryView = bar
            let send = s.button("Send") { [weak field] in $0.say("sent: \(field?.text ?? "")") }
            s.place(send, [
                send.centerXAnchor.constraint(equalTo: s.view.centerXAnchor),
                send.bottomAnchor.constraint(equalTo: s.view.keyboardLayoutGuide.topAnchor, constant: -8)
            ])
        }
    },
    .uiKit("uikit-secure") {
        ColumnScreen { s in
            let field = s.field("Password")
            field.isSecureTextEntry = true
            s.button("Show") { [weak field] in
                field?.isSecureTextEntry.toggle()
                $0.say(field?.isSecureTextEntry == true ? "hidden" : "shown")
            }
            s.button("Sign in") { [weak field] in $0.say("signed in with \(field?.text?.count ?? 0) letters") }
        }
    },
    .uiKit("uikit-textview") {
        ColumnScreen { s in
            let text = UITextView()
            text.backgroundColor = .secondarySystemBackground
            text.font = .preferredFont(forTextStyle: .body)
            text.accessibilityIdentifier = "note"
            text.heightAnchor.constraint(equalToConstant: 120).isActive = true
            s.column.addArrangedSubview(text)
            s.button("Count") { [weak text] in
                let lines = (text?.text ?? "").split(separator: "\n")
                $0.say("\(lines.count) lines, last: \(lines.last ?? "")")
            }
        }
    },
    .uiKit("uikit-tabs") {
        let home = ColumnScreen { s in
            s.button("New message") {
                let item = $0.tabBarController?.viewControllers?.last?.tabBarItem
                item?.badgeValue = String((item?.badgeValue.flatMap(Int.init) ?? 0) + 1)
                $0.say("arrived")
            }
        }
        let messages = ColumnScreen { s in
            s.button("Mark as read") {
                $0.tabBarItem.badgeValue = nil
                $0.say("read")
            }
        }
        home.tabBarItem = UITabBarItem(title: "Home", image: UIImage(systemName: "house"), tag: 0)
        messages.tabBarItem = UITabBarItem(title: "Messages", image: UIImage(systemName: "envelope"), tag: 1)
        let tabs = UITabBarController()
        tabs.viewControllers = [home, messages]
        return tabs
    }
]

private final class WheelScreen: ColumnScreen, UIPickerViewDataSource, UIPickerViewDelegate {
    private let sizes = ["Small", "Medium", "Large", "Huge"], wheel = UIPickerView()

    override func viewDidLoad() {
        super.viewDidLoad()
        wheel.dataSource = self
        wheel.delegate = self
        column.addArrangedSubview(wheel)
        button("Order") { [sizes, weak wheel] in $0.say("ordered: \(sizes[wheel?.selectedRow(inComponent: 0) ?? 0])") }
    }

    func numberOfComponents(in pickerView: UIPickerView) -> Int { 1 }
    func pickerView(_ pickerView: UIPickerView, numberOfRowsInComponent component: Int) -> Int { sizes.count }
    func pickerView(_ pickerView: UIPickerView, titleForRow row: Int, forComponent component: Int) -> String? { sizes[row] }
}
