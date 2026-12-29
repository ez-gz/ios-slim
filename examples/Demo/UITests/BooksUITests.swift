import XCTest

// Ordinary XCUITests, written the way most are: nothing in them knows about ios-slim.

final class BrowseUITests: XCTestCase {
    override func setUp() { continueAfterFailure = false }

    func testBooksLoad() {
        let app = XCUIApplication(); app.launch()
        XCTAssertTrue(app.buttons["book-0"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["book-1"].exists)
    }

    func testOpenABookAndGoBack() {
        let app = XCUIApplication(); app.launch()
        XCTAssertTrue(app.buttons["book-1"].waitForExistence(timeout: 10))
        app.buttons["book-1"].tap()
        XCTAssertTrue(app.navigationBars["The Lantern 2"].waitForExistence(timeout: 5))
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(app.buttons["book-1"].waitForExistence(timeout: 5))
    }

    func testScrollToTheEnd() {
        let app = XCUIApplication(); app.launch()
        XCTAssertTrue(app.buttons["book-0"].waitForExistence(timeout: 10))
        for _ in 0..<8 where !app.buttons["book-39"].exists { app.swipeUp() }
        XCTAssertTrue(app.buttons["book-39"].waitForExistence(timeout: 3))
    }

    func testAnEmptyLibrarySaysSo() {
        let app = XCUIApplication(); app.launchArguments = ["-empty"]; app.launch()
        XCTAssertTrue(app.staticTexts["noBooks"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["book-0"].exists)
    }
}

final class SearchUITests: XCTestCase {
    override func setUp() { continueAfterFailure = false }

    func testSearchNarrowsTheList() {
        let app = XCUIApplication(); app.launch()
        XCTAssertTrue(app.buttons["book-0"].waitForExistence(timeout: 10))
        app.searchFields.firstMatch.tap()
        app.searchFields.firstMatch.typeText("Glacier")
        XCTAssertTrue(app.buttons["book-0"].waitForNonExistence(timeout: 5))
        XCTAssertTrue(app.buttons["book-4"].exists)
    }

    func testNothingFound() {
        let app = XCUIApplication(); app.launchArguments = ["-books", "5"]; app.launch()
        XCTAssertTrue(app.buttons["book-0"].waitForExistence(timeout: 10))
        app.searchFields.firstMatch.tap()
        app.searchFields.firstMatch.typeText("zzz")
        XCTAssertTrue(app.staticTexts["noBooks"].waitForExistence(timeout: 5))
    }
}

final class AddUITests: XCTestCase {
    override func setUp() { continueAfterFailure = false }

    func testAddABook() {
        let app = XCUIApplication(); app.launchArguments = ["-books", "3"]; app.launch()
        XCTAssertTrue(app.buttons["book-0"].waitForExistence(timeout: 10))
        app.buttons["add"].tap()
        XCTAssertTrue(app.textFields["title"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Save"].isEnabled)
        app.textFields["title"].tap()
        app.textFields["title"].typeText("Tide")
        app.textFields["author"].tap()
        app.textFields["author"].typeText("E. Shaw")
        app.buttons["Save"].tap()
        XCTAssertTrue(app.staticTexts["notice"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["book-3"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["notice"].waitForNonExistence(timeout: 5))
    }

    func testCancelAddsNothing() {
        let app = XCUIApplication(); app.launchArguments = ["-books", "3"]; app.launch()
        XCTAssertTrue(app.buttons["book-0"].waitForExistence(timeout: 10))
        app.buttons["add"].tap()
        XCTAssertTrue(app.buttons["Cancel"].waitForExistence(timeout: 5))
        app.buttons["Cancel"].tap()
        XCTAssertTrue(app.buttons["Cancel"].waitForNonExistence(timeout: 5))
        XCTAssertFalse(app.buttons["book-3"].exists)
    }
}

final class BookUITests: XCTestCase {
    override func setUp() { continueAfterFailure = false }

    private func openFirst(_ app: XCUIApplication) {
        XCTAssertTrue(app.buttons["book-0"].waitForExistence(timeout: 10))
        app.buttons["book-0"].tap()
        XCTAssertTrue(app.buttons["toggleRead"].waitForExistence(timeout: 5))
    }

    func testMarkAsRead() {
        let app = XCUIApplication(); app.launch()
        openFirst(app)
        app.buttons["toggleRead"].tap()
        XCTAssertTrue(app.buttons["Mark as unread"].waitForExistence(timeout: 5))
    }

    func testRemove() {
        let app = XCUIApplication(); app.launch()
        openFirst(app)
        app.buttons["remove"].tap()
        XCTAssertTrue(app.alerts.buttons["Remove it"].waitForExistence(timeout: 5))
        app.alerts.buttons["Remove it"].tap()
        XCTAssertTrue(app.buttons["book-1"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["book-0"].exists)
    }

    func testKeep() {
        let app = XCUIApplication(); app.launch()
        openFirst(app)
        app.buttons["remove"].tap()
        XCTAssertTrue(app.alerts.buttons["Keep it"].waitForExistence(timeout: 5))
        app.alerts.buttons["Keep it"].tap()
        XCTAssertTrue(app.alerts.firstMatch.waitForNonExistence(timeout: 5))
        XCTAssertTrue(app.buttons["remove"].isHittable)
    }
}

final class SettingsUITests: XCTestCase {
    override func setUp() { continueAfterFailure = false }

    func testAbout() {
        let app = XCUIApplication(); app.launch()
        app.tabBars.buttons["Settings"].firstMatch.tap()
        XCTAssertTrue(app.buttons["about"].waitForExistence(timeout: 5))
        app.buttons["about"].tap()
        XCTAssertTrue(app.staticTexts["version"].waitForExistence(timeout: 5))
    }

    func testHideAuthors() {
        let app = XCUIApplication(); app.launchArguments = ["-books", "3"]; app.launch()
        XCTAssertTrue(app.buttons["book-0"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["book-0"].label.contains("A. Moss"))
        app.tabBars.buttons["Settings"].firstMatch.tap()
        let toggle = app.switches["showAuthors"]
        XCTAssertTrue(toggle.waitForExistence(timeout: 5))
        toggle.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()
        app.tabBars.buttons["Books"].firstMatch.tap()
        XCTAssertTrue(app.buttons["book-0"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["book-0"].label.contains("A. Moss"))
    }
}
