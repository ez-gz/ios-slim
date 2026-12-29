import SwiftUI

private let food = ["Apples", "Bread", "Cheese", "Dates"]

let swiftUILists: [Screen] = [
    .swiftUI("swiftui-swipe") { log in
        With(food) { $rows in
            List(rows, id: \.self) { row in
                Text(row)
                    .swipeActions {
                        Button("Delete", role: .destructive) {
                            rows.removeAll { $0 == row }
                            log.say("deleted: \(row)")
                        }
                        Button("Flag") { log.say("flagged: \(row)") }
                    }
                    .swipeActions(edge: .leading) { Button("Pin") { log.say("pinned: \(row)") } }
            }
        }
    },
    .swiftUI("swiftui-edit") { log in
        With(food) { $rows in
            List {
                ForEach(rows, id: \.self) { Text($0) }
                    .onDelete { places in
                        log.say("deleted: \(places.map { rows[$0] }.joined())")
                        rows.remove(atOffsets: places)
                    }
                    .onMove { places, to in
                        log.say("moved: \(places.map { rows[$0] }.joined())")
                        rows.move(fromOffsets: places, toOffset: to)
                    }
            }
            .toolbar { EditButton() }
        }
    },
    .swiftUI("swiftui-refresh") { log in
        With(food) { rows in
            List(rows.wrappedValue, id: \.self) { Text($0) }.refreshable {
                try? await Task.sleep(for: .seconds(1))
                rows.wrappedValue.insert("News \(rows.wrappedValue.count - 3)", at: 0)
                log.say("refreshed")
            }
        }
    },
    .swiftUI("swiftui-search") { SearchScreen(log: $0) },
    .swiftUI("swiftui-pages") { log in
        With(1) { $page in
            TabView(selection: $page) {
                ForEach(1...3, id: \.self) { n in
                    Text("Page \(n)").frame(maxWidth: .infinity, maxHeight: .infinity).background(.teal).tag(n)
                }
            }
            .tabViewStyle(.page)
            .onChange(of: page) { log.say("page: \(page)") }
        }
    },
    .swiftUI("swiftui-grid") { log in
        ScrollView {
            LazyVGrid(columns: [GridItem(), GridItem(), GridItem()]) {
                ForEach(1...120, id: \.self) { n in
                    Button("Item \(n)") { log.say("opened: Item \(n)") }.frame(maxWidth: .infinity, minHeight: 60)
                }
            }
        }
    },
    Screen(name: "swiftui-stack") { UIHostingController(rootView: StackScreen()) }
]

private struct SearchScreen: View {
    let log: Log
    @State private var query = ""
    private let fruits = ["Apple", "Banana", "Peach", "Pear"]

    var body: some View {
        let found = fruits.filter { query.isEmpty || $0.localizedCaseInsensitiveContains(query) }
        List(found, id: \.self) { fruit in Button("Open \(fruit)") { log.say("opened: \(fruit)") } }
            .searchable(text: $query)
            .searchSuggestions {
                if !query.isEmpty && !fruits.contains(query) { ForEach(found, id: \.self) { Text($0).searchCompletion($0) } }
            }
    }
}

private struct StackScreen: View {
    @State private var log = Log()
    @State private var path: [Int] = []

    var body: some View {
        NavigationStack(path: $path) { level(0).navigationDestination(for: Int.self) { level($0) } }
            .onChange(of: path) { log.say("depth: \(path.count)") }
    }

    private func level(_ number: Int) -> some View {
        VStack(spacing: 16) {
            LogLabel(log: log)
            if number < 3 { NavigationLink("Go deeper", value: number + 1) }
            Button("Back to the start") { path = [] }
        }
        .navigationTitle("Level \(number)")
    }
}
