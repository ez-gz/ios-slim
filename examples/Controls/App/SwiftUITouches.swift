import SwiftUI

let swiftUITouches: [Screen] = [
    .swiftUI("swiftui-context-menu") { log in
        tile("Photo", .yellow).contextMenu {
            ForEach(["Favorite", "Share"], id: \.self) { name in Button(name) { log.say("did: \(name)") } }
        }
    },
    .swiftUI("swiftui-drag") { DragScreen(log: $0) },
    .swiftUI("swiftui-long-press") { log in
        tile("Hold me", .pink).gesture(LongPressGesture(minimumDuration: 1).onEnded { _ in log.say("held") })
    },
    .swiftUI("swiftui-double-tap") { log in
        tile("Photo", .yellow).onTapGesture(count: 2) { log.say("zoomed") }.onTapGesture { log.say("opened") }
    }
]

private func tile(_ text: String, _ color: Color, width: CGFloat = .infinity) -> some View {
    Text(text).frame(maxWidth: width).frame(height: 80).background(color).contentShape(Rectangle())
}

private struct DragScreen: View {
    let log: Log
    @State private var offset = CGSize.zero
    @State private var basket = CGRect.zero

    var body: some View {
        HStack {
            tile("Ball", .orange, width: 80).offset(offset).gesture(
                DragGesture(coordinateSpace: .named("row"))
                    .onChanged { offset = $0.translation }
                    .onEnded {
                        log.say(basket.contains($0.location) ? "in the basket" : "missed")
                        withAnimation(.spring) { offset = .zero }
                    }
            )
            Spacer()
            tile("Basket", .brown, width: 80)
                .onGeometryChange(for: CGRect.self) { $0.frame(in: .named("row")) } action: { basket = $0 }
        }
        .coordinateSpace(.named("row"))
    }
}
