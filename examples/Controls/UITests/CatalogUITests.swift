import XCTest

// Ordinary XCUITests: nothing in them knows about ios-slim. Each screen says what happened last and how many things have happened, as in
// "chosen: Red #1", so a tap that is lost or made twice shows in the number.

class ScreenTestCase: XCTestCase {
    let app = XCUIApplication()

    override func setUp() { continueAfterFailure = false }

    func open(_ screen: String) {
        app.launchArguments = ["-screen", screen]
        app.launch()
        see("nothing yet")
    }

    func see(_ text: String, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertTrue(app.staticTexts[text].firstMatch.waitForExistence(timeout: 10), "\"\(text)\" didn't appear", file: file, line: line)
    }

    @discardableResult
    func waitFor(_ element: XCUIElement, file: StaticString = #filePath, line: UInt = #line) -> XCUIElement {
        XCTAssertTrue(element.waitForExistence(timeout: 10), "\(element) didn't appear", file: file, line: line)
        return element
    }

    func waitUntilGone(_ element: XCUIElement, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertTrue(element.waitForNonExistence(timeout: 10), "\(element) is still there", file: file, line: line)
    }

    /// Taps one button after the other, each as soon as it is there.
    func tap(_ buttons: String..., file: StaticString = #filePath, line: UInt = #line) {
        for button in buttons { waitFor(app.buttons[button].firstMatch, file: file, line: line).tap() }
    }

    func button(_ format: String, _ text: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label \(format) %@", text)).firstMatch
    }

    func row(_ text: String) -> XCUIElement { app.cells.containing(.staticText, identifier: text).firstMatch }

    func drag(_ element: XCUIElement, by dy: CGFloat, file: StaticString = #filePath, line: UInt = #line) {
        let start = waitFor(element, file: file, line: line).coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
        start.press(forDuration: 0.1, thenDragTo: start.withOffset(CGVector(dx: 0, dy: dy)))
    }

    /// Taps beside a popover, near the bottom of the screen.
    func tapOutside() { app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.95)).tap() }
}

final class CatalogUITests: ScreenTestCase {
    func testOpenAScreenAndSwipeItAway() {
        app.launch()
        waitFor(app.staticTexts["uikit-stepper"]).tap()
        tap("Increment")
        see("tickets: 1 #1")
        drag(app.navigationBars["uikit-stepper"], by: 600)
        waitUntilGone(app.navigationBars["uikit-stepper"])
        waitFor(app.staticTexts["uikit-segmented"]).tap()
        tap("Week")
        see("shown: Week #1")
    }
}

/// What a UIKit screen and its SwiftUI twin have in common.
extension ScreenTestCase {
    func checkMenu(_ screen: String) {
        open(screen)
        tap("Actions", "Copy")
        see("picked: Copy #1")
        tap("Actions", "Share", "Mail")
        see("picked: Mail #2")
    }

    func checkSlider(_ screen: String) {
        open(screen)
        app.sliders.firstMatch.adjust(toNormalizedSliderPosition: 0.9)
        see("volume: loud #1")
        app.sliders.firstMatch.adjust(toNormalizedSliderPosition: 0.1)
        see("volume: quiet #2")
    }

    func checkStepper(_ screen: String) {
        open(screen)
        let more = waitFor(button("ENDSWITH", "Increment"))   // on a busy Mac it comes up to 2 s after the text
        for _ in 0..<3 { more.tap() }
        see("tickets: 3 #3")
        button("ENDSWITH", "Decrement").tap()
        see("tickets: 2 #4")
    }

    func checkSwipeActions(_ screen: String) {
        open(screen)
        row("Bread").swipeLeft()
        tap("Flag")
        see("flagged: Bread #1")
        row("Apples").swipeLeft()
        tap("Delete")
        see("deleted: Apples #2")
        waitUntilGone(app.staticTexts["Apples"])
        row("Cheese").swipeRight()
        tap("Pin")
        see("pinned: Cheese #3")
    }

    func checkRefresh(_ screen: String) {
        open(screen)
        for (n, first) in [(1, "Apples"), (2, "News 1")] {
            drag(row(first), by: 400)
            see("refreshed #\(n)")
            see("News \(n)")
        }
    }

    func checkPages(_ screen: String) {
        open(screen)
        app.swipeLeft()
        see("page: 2 #1")
        app.swipeLeft()
        see("page: 3 #2")
        app.swipeRight()
        see("page: 2 #3")
    }

    func checkColors(_ screen: String) {
        open(screen)
        tap("Choose a color", "Red")
        see("chosen: Red #1")
        waitUntilGone(app.buttons["Red"].firstMatch)
        tap("Choose a color", "Blue")
        see("chosen: Blue #2")
    }

    /// Opens something and closes it with its own button, twice.
    func checkTwice(_ screen: String, _ open: String, _ close: String, says: String) {
        self.open(screen)
        for n in 1...2 {
            tap(open, close)
            see("\(says) #\(n)")
        }
    }

    func checkContextMenu(_ screen: String) {
        open(screen)
        for (n, name) in [(1, "Favorite"), (2, "Share")] {
            app.staticTexts["Photo"].press(forDuration: 1)
            tap(name)
            see("did: \(name) #\(n)")
            waitUntilGone(app.buttons[name])
        }
    }

    func checkDrag(_ screen: String) {
        open(screen)
        for n in 1...2 {
            app.staticTexts["Ball"].press(forDuration: 0.1, thenDragTo: app.staticTexts["Basket"])
            see("in the basket #\(n)")
        }
    }

    func checkDoubleTap(_ screen: String) {
        open(screen)
        let photo = app.descendants(matching: .any)["Photo"].firstMatch // UIKit calls a label that can be tapped a button.
        photo.doubleTap()
        see("zoomed #1")
        photo.tap()
        see("opened #2")
        photo.tap()
        see("opened #3")
    }
}
