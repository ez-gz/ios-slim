import Foundation
import Observation

struct Book: Identifiable, Hashable {
    let id: Int
    var title: String
    var author: String
    var isRead = false
}

/// The app's data, from a pretend server that takes a moment to answer.
@MainActor @Observable
final class Store {
    private(set) var books: [Book] = []
    private(set) var isLoading = false
    var showsAuthors = true
    var notice: String?

    init() { apply(ProcessInfo.processInfo.arguments) }

    /// What a launch does with its arguments: `-books N` (default 40), `-empty`.
    func apply(_ arguments: [String]) {
        let count = arguments.firstIndex(of: "-books").flatMap { Int(arguments[$0 + 1]) } ?? 40
        server = arguments.contains("-empty") ? [] : Self.library(count)
        books = []
        showsAuthors = true
        notice = nil
    }

    func load() async {
        guard books.isEmpty else { return }
        isLoading = true
        try? await Task.sleep(for: .milliseconds(250))
        books = server
        isLoading = false
    }

    func add(_ title: String, by author: String) async {
        try? await Task.sleep(for: .milliseconds(200))
        books.insert(Book(id: (books.map(\.id).max() ?? 0) + 1, title: title, author: author), at: 0)
        notice = "Added \(title)"
        try? await Task.sleep(for: .seconds(2))
        notice = nil
    }

    func toggleRead(_ book: Book) {
        guard let at = books.firstIndex(where: { $0.id == book.id }) else { return }
        books[at].isRead.toggle()
    }

    func remove(_ book: Book) { books.removeAll { $0.id == book.id } }

    private var server: [Book] = []
    nonisolated static func library(_ count: Int) -> [Book] {
        let nouns = ["River", "Lantern", "Harbor", "Orchard", "Glacier", "Compass", "Meadow", "Signal"]
        let people = ["A. Moss", "B. Reed", "C. Vale", "D. Finch"]
        return (0..<max(count, 0)).map { Book(id: $0, title: "The \(nouns[$0 % nouns.count]) \($0 + 1)", author: people[$0 % people.count]) }
    }
}
