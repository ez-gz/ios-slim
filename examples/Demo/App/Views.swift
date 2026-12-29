import SwiftUI

struct BooksView: View {
    @Environment(Store.self) private var store
    @State private var search = ""
    @State private var isAdding = false

    private var shown: [Book] {
        search.isEmpty ? store.books : store.books.filter { $0.title.localizedCaseInsensitiveContains(search) }
    }

    var body: some View {
        NavigationStack {
            List(shown) { book in
                NavigationLink(value: book.id) {
                    HStack {
                        VStack(alignment: .leading) {
                            Text(book.title)
                            if store.showsAuthors { Text(book.author).font(.caption).foregroundStyle(.secondary) }
                        }
                        Spacer()
                        if book.isRead { Image(systemName: "checkmark").accessibilityLabel("Read") }
                    }
                }
                .accessibilityIdentifier("book-\(book.id)")
            }
            .overlay {
                if store.isLoading { ProgressView() }
                else if shown.isEmpty { Text("No books").accessibilityIdentifier("noBooks") }
            }
            .safeAreaInset(edge: .bottom) {
                if let notice = store.notice {
                    Text(notice).padding().background(.thinMaterial, in: .capsule).accessibilityIdentifier("notice")
                }
            }
            .searchable(text: $search)
            .navigationTitle("Books")
            .navigationDestination(for: Int.self) { BookView(id: $0) }
            .toolbar { Button("Add", systemImage: "plus") { isAdding = true }.accessibilityIdentifier("add") }
            .sheet(isPresented: $isAdding) { AddView() }
            .task { await store.load() }
        }
    }
}

struct BookView: View {
    @Environment(Store.self) private var store
    @Environment(\.dismiss) private var dismiss
    let id: Int
    @State private var isAsking = false

    var body: some View {
        if let book = store.books.first(where: { $0.id == id }) {
            Form {
                LabeledContent("Author", value: book.author)
                Button(book.isRead ? "Mark as unread" : "Mark as read") { store.toggleRead(book) }
                    .accessibilityIdentifier("toggleRead")
                Button("Remove", role: .destructive) { isAsking = true }.accessibilityIdentifier("remove")
            }
            .navigationTitle(book.title)
            .alert("Remove this book?", isPresented: $isAsking) {
                Button("Remove it", role: .destructive) { dismiss(); store.remove(book) }
                Button("Keep it", role: .cancel) {}
            }
        }
    }
}

struct AddView: View {
    @Environment(Store.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var title = ""
    @State private var author = ""
    @State private var isSaving = false

    var body: some View {
        NavigationStack {
            Form {
                TextField("Title", text: $title).accessibilityIdentifier("title")
                TextField("Author", text: $author).accessibilityIdentifier("author")
            }
            .navigationTitle("New book")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        isSaving = true
                        Task { await store.add(title, by: author) }
                        dismiss()
                    }
                    .disabled(title.isEmpty || isSaving)
                }
            }
        }
    }
}

struct SettingsView: View {
    @Environment(Store.self) private var store

    var body: some View {
        @Bindable var store = store
        NavigationStack {
            Form {
                Toggle("Show authors", isOn: $store.showsAuthors).accessibilityIdentifier("showAuthors")
                NavigationLink("About") { Text("Demo 1.0").accessibilityIdentifier("version").navigationTitle("About") }
                    .accessibilityIdentifier("about")
            }
            .navigationTitle("Settings")
        }
    }
}
