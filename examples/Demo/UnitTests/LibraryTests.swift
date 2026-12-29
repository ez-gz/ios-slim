import Testing
@testable import Demo

@Test func libraryHasAsManyBooksAsAsked() {
    #expect(Store.library(0).isEmpty)
    #expect(Store.library(12).count == 12)
    #expect(Set(Store.library(40).map(\.id)).count == 40)
}
