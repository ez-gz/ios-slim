import SwiftUI

let swiftUISheets: [Screen] = [
    .swiftUI("swiftui-dialog") { log in
        With(false) { $isAsking in
            Button("Choose a color") { isAsking = true }
                .confirmationDialog("Color", isPresented: $isAsking, titleVisibility: .visible) {
                    ForEach(["Red", "Blue"], id: \.self) { name in Button(name) { log.say("chosen: \(name)") } }
                }
        }
    },
    .swiftUI("swiftui-alert") { AlertScreen(log: $0) },
    .swiftUI("swiftui-sheet") { SheetScreen(log: $0) },
    .swiftUI("swiftui-cover") { log in
        With(false) { $isShown in
            Button("Open") { isShown = true }
                .fullScreenCover(isPresented: $isShown) { log.say("closed") } content: { Button("Close") { isShown = false } }
        }
    },
    .swiftUI("swiftui-popover") { log in
        With(false) { $isShown in
            Button("Style") { isShown = true }
                .popover(isPresented: $isShown) {
                    Button("Bold") {
                        isShown = false
                        log.say("style: Bold")
                    }
                    .padding(40)
                    .presentationCompactAdaptation(.popover)
                }
                .onChange(of: isShown) { if !isShown { log.say("popover closed") } }
        }
    },
    .swiftUI("swiftui-insertion") { InsertionScreen(log: $0) },
    .swiftUI("swiftui-matched") { MatchedScreen(log: $0) },
    .swiftUI("swiftui-pulse") { log in
        With(false) { $isLarge in
            HStack(spacing: 60) {
                Circle().fill(.red).frame(width: 40, height: 40).scaleEffect(isLarge ? 1.5 : 1)
                    .animation(.easeInOut(duration: 0.5).repeatForever(), value: isLarge)
                    .onAppear { isLarge = true }
                TimelineView(.periodic(from: .now, by: 0.2)) { time in Text(time.date, format: .dateTime.second()) }
                Button("Stop") { log.say("stopped") }.buttonStyle(.bordered)
            }
        }
    }
]

private struct AlertScreen: View {
    let log: Log
    @State private var isAsking = false
    @State private var name = ""

    var body: some View {
        Button("Rename") {
            name = ""
            isAsking = true
        }
        .alert("New name", isPresented: $isAsking) {
            TextField("Name", text: $name)
            Button("Save") { log.say("renamed: \(name)") }
            Button("Cancel", role: .cancel) { log.say("canceled") }
        }
    }
}

private struct SheetScreen: View {
    let log: Log
    @State private var isShown = false
    @State private var isConfirmed = false
    @State private var detent = PresentationDetent.medium

    var body: some View {
        Button("Show details") {
            isConfirmed = false
            detent = .medium
            isShown = true
        }
        .sheet(isPresented: $isShown) { log.say(isConfirmed ? "confirmed" : "swiped away") } content: {
            VStack(spacing: 16) {
                Text(detent == .large ? "size: large" : "size: medium").frame(maxWidth: .infinity)
                Button("Confirm") {
                    isConfirmed = true
                    isShown = false
                }
                Spacer()
            }
            .padding(.top, 32)
            .presentationDetents([.medium, .large], selection: $detent)
        }
    }
}

private struct InsertionScreen: View {
    let log: Log
    @State private var rows: [Int] = []
    @State private var next = 1

    var body: some View {
        Button("Add") {
            withAnimation { rows.insert(next, at: 0) }
            log.say("added: \(next)")
            next += 1
        }
        ForEach(rows, id: \.self) { row in
            Button("Remove \(row)") {
                withAnimation { rows.removeAll { $0 == row } }
                log.say("removed: \(row)")
            }
            .buttonStyle(.bordered)
            .transition(.move(edge: .leading).combined(with: .opacity))
        }
    }
}

private struct MatchedScreen: View {
    let log: Log
    @State private var isOpen = false
    @Namespace private var space

    var body: some View {
        if isOpen {
            Spacer()
            card("Close card", height: 300)
        } else {
            card("Open card", height: 60).frame(width: 140)
        }
    }

    private func card(_ title: String, height: CGFloat) -> some View {
        Button {
            withAnimation(.spring(duration: 0.6)) { isOpen.toggle() }
            log.say(isOpen ? "opened" : "closed")
        } label: {
            Text(title).frame(maxWidth: .infinity).frame(height: height)
                .background(RoundedRectangle(cornerRadius: 16).fill(.yellow).matchedGeometryEffect(id: "card", in: space))
        }
    }
}
