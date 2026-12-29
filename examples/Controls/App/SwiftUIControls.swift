import SwiftUI

/// What happened last, and how many things have happened: "chosen: Red #1".
@Observable final class Log {
    private(set) var text = "nothing yet"
    private var count = 0

    func say(_ what: String) {
        count += 1
        text = "\(what) #\(count)"
    }
}

struct LogLabel: View {
    let log: Log

    var body: some View { Text(log.text) }
}

/// A column under a label with the log.
struct Page<Content: View>: View {
    let log: Log
    let content: Content

    var body: some View {
        NavigationStack {
            VStack(spacing: 16) {
                LogLabel(log: log)
                content
            }
            .padding()
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        }
    }
}

/// Gives a screen that is written in a list a `@State`.
struct With<Value, Content: View>: View {
    @State private var value: Value
    private let content: (Binding<Value>) -> Content

    init(_ value: Value, @ViewBuilder content: @escaping (Binding<Value>) -> Content) {
        _value = State(initialValue: value)
        self.content = content
    }

    var body: some View { content($value) }
}

let swiftUIControls: [Screen] = [
    .swiftUI("swiftui-menu") { log in
        let pick = { (name: String) in Button(name) { log.say("picked: \(name)") } }
        return Menu("Actions") {
            pick("Copy")
            pick("Move")
            Menu("Share") {
                pick("Mail")
                pick("Message")
            }
        }
    },
    .swiftUI("swiftui-picker-menu") { PickerScreen(log: $0, style: .menu) },
    .swiftUI("swiftui-picker-wheel") { PickerScreen(log: $0, style: .wheel) },
    .swiftUI("swiftui-picker-segmented") { PickerScreen(log: $0, style: .segmented) },
    .swiftUI("swiftui-picker-link") { PickerScreen(log: $0, style: .navigationLink) },
    .swiftUI("swiftui-date") { log in
        let english = Locale(identifier: "en_US")
        return With(Calendar.current.date(from: DateComponents(year: 2026, month: 3, day: 10)) ?? .now) { $date in
            DatePicker("Day", selection: $date, displayedComponents: .date)
                .datePickerStyle(.wheel).labelsHidden().environment(\.locale, english)
            Button("Book") { log.say("booked: \(date.formatted(.dateTime.month(.wide).day().locale(english)))") }
        }
    },
    .swiftUI("swiftui-slider") { log in
        With(0.5) { $volume in
            Slider(value: $volume) { Text("Volume") } onEditingChanged: { editing in
                if !editing { log.say(volume > 0.5 ? "volume: loud" : "volume: quiet") }
            }
        }
    },
    .swiftUI("swiftui-stepper") { log in
        With(0) { $n in Stepper("Tickets", value: $n, in: 0...9).onChange(of: n) { log.say("tickets: \(n)") } }
    },
    .swiftUI("swiftui-toggle") { log in
        With(false) { $isOn in Toggle("Wi-Fi", isOn: $isOn).onChange(of: isOn) { log.say(isOn ? "wifi: on" : "wifi: off") } }
    },
    .swiftUI("swiftui-disclosure") { log in
        DisclosureGroup("Advanced") { Button("Reset") { log.say("reset") }.padding() }
    },
    .swiftUI("swiftui-focus") { FocusScreen(log: $0) },
    .swiftUI("swiftui-keyboard") { KeyboardScreen(log: $0) },
    .swiftUI("swiftui-progress") { log in
        With(false) { $isLoading in
            Button("Load") { isLoading = true }.disabled(isLoading)
            if isLoading {
                ProgressView().task {
                    try? await Task.sleep(for: .seconds(1))
                    isLoading = false
                    log.say("loaded")
                }
            }
        }
    }
]

private struct PickerScreen<Style: PickerStyle>: View {
    let log: Log, style: Style
    @State private var size = "Small"
    @State private var changes = 0

    var body: some View {
        Text("changed \(changes)x")
        Button("Order") { log.say("ordered: \(size)") }
        Form {
            Picker("Size", selection: $size) { ForEach(["Small", "Medium", "Large"], id: \.self) { Text($0) } }.pickerStyle(style)
        }
        .onChange(of: size) { changes += 1 }
    }
}

private struct FocusScreen: View {
    private enum Field { case first, last }
    let log: Log
    @State private var first = ""
    @State private var last = ""
    @FocusState private var focus: Field?

    var body: some View {
        Group {
            TextField("First name", text: $first).focused($focus, equals: .first).submitLabel(.next).onSubmit { focus = .last }
            TextField("Last name", text: $last).focused($focus, equals: .last).submitLabel(.done)
                .onSubmit { log.say("signed up: \(first) \(last)") }
        }
        .textFieldStyle(.roundedBorder).autocorrectionDisabled()
        Text(focus == .first ? "typing the first name" : focus == .last ? "typing the last name" : "not typing")
    }
}

private struct KeyboardScreen: View {
    let log: Log
    @State private var amount = ""
    @FocusState private var isTyping: Bool

    var body: some View {
        TextField("Amount", text: $amount).textFieldStyle(.roundedBorder).keyboardType(.decimalPad).focused($isTyping)
            .toolbar {
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("Done") {
                        isTyping = false
                        log.say("amount: \(amount)")
                    }
                }
            }
        Spacer()
        Button("Pay") { log.say("paid: \(amount)") }.buttonStyle(.borderedProminent)
    }
}
