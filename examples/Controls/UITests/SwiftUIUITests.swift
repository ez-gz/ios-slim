import XCTest

final class SwiftUIControlsUITests: ScreenTestCase {
    func testMenu() { checkMenu("swiftui-menu") }
    func testSlider() { checkSlider("swiftui-slider") }
    func testStepper() { checkStepper("swiftui-stepper") }

    func testMenuPicker() {
        open("swiftui-picker-menu")
        button("BEGINSWITH", "Size").tap()
        tap("Large")
        see("changed 1x")
        tap("Order")
        see("ordered: Large #1")
    }

    func testWheelPicker() {
        open("swiftui-picker-wheel")
        app.pickerWheels.firstMatch.adjust(toPickerWheelValue: "Large")
        tap("Order")
        see("ordered: Large #1")
    }

    func testSegmentedPicker() {
        open("swiftui-picker-segmented")
        tap("Medium")
        see("changed 1x")
        tap("Large")
        see("changed 2x")
        tap("Order")
        see("ordered: Large #1")
    }

    func testPickerOnItsOwnPage() {
        open("swiftui-picker-link")
        button("BEGINSWITH", "Size").tap()
        tap("Medium")
        see("changed 1x")
        tap("Order")
        see("ordered: Medium #1")
    }

    func testDateWheels() {
        open("swiftui-date")
        let wheels = app.datePickers.pickerWheels
        waitFor(wheels.element(boundBy: 0)).adjust(toPickerWheelValue: "June")
        wheels.element(boundBy: 1).adjust(toPickerWheelValue: "15")
        tap("Book")
        see("booked: June 15 #1")
    }

    func testToggle() {
        open("swiftui-toggle")
        let knob = app.switches["Wi-Fi"].firstMatch.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5))
        knob.tap()
        see("wifi: on #1")
        knob.tap()
        see("wifi: off #2")
    }

    func testDisclosure() {
        open("swiftui-disclosure")
        tap("Advanced", "Reset")
        see("reset #1")
        tap("Advanced")
        waitUntilGone(app.buttons["Reset"])
        tap("Advanced", "Reset")
        see("reset #2")
    }

    func testReturnMovesTheFocus() {
        open("swiftui-focus")
        app.textFields["First name"].tap()
        see("typing the first name")
        app.textFields["First name"].typeText("Ada\n")
        see("typing the last name")
        app.textFields["Last name"].typeText("Moss\n")
        see("signed up: Ada Moss #1")
        see("not typing")
    }

    func testToolbarInTheKeyboard() {
        open("swiftui-keyboard")
        app.textFields["Amount"].tap()
        app.textFields["Amount"].typeText("42")
        tap("Done")
        see("amount: 42 #1")
        waitUntilGone(app.keyboards.firstMatch)
        tap("Pay")
        see("paid: 42 #2")
    }

    func testProgress() {
        open("swiftui-progress")
        for n in 1...2 {
            tap("Load")
            see("loaded #\(n)")
            waitUntilGone(app.activityIndicators.firstMatch)
        }
    }
}

final class SwiftUIListsUITests: ScreenTestCase {
    func testSwipeActions() { checkSwipeActions("swiftui-swipe") }
    func testRefreshable() { checkRefresh("swiftui-refresh") }
    func testPages() { checkPages("swiftui-pages") }

    // In edit mode the text of a row is "Remove, Bread".
    func testDeleteInEditMode() {
        open("swiftui-edit")
        tap("Edit")
        waitFor(row("Remove, Bread")).coordinate(withNormalizedOffset: CGVector(dx: 0.09, dy: 0.5)).tap()
        tap("Delete")
        see("deleted: Bread #1")
        waitUntilGone(app.staticTexts["Remove, Bread"])
    }

    func testReorder() {
        open("swiftui-edit")
        tap("Edit")
        waitFor(button("BEGINSWITH", "Reorder Apples"))
            .press(forDuration: 0.6, thenDragTo: button("BEGINSWITH", "Reorder Cheese"), withVelocity: .slow, thenHoldForDuration: 0.5)
        see("moved: Apples #1")
        XCTAssertGreaterThan(app.staticTexts["Remove, Apples"].frame.minY, app.staticTexts["Remove, Bread"].frame.minY)
    }

    func testSearchWithSuggestions() {
        open("swiftui-search")
        app.searchFields.firstMatch.tap()
        app.searchFields.firstMatch.typeText("Pe")
        waitFor(app.descendants(matching: .any)["Pear"].firstMatch).tap()
        waitUntilGone(app.buttons["Open Peach"])
        tap("Open Pear")
        see("opened: Pear #1")
    }

    func testFarDownInAGrid() {
        open("swiftui-grid")
        tap("Item 1")
        see("opened: Item 1 #1")
        let last = app.buttons["Item 120"]
        for _ in 0..<15 where !last.isHittable { app.swipeUp() }
        waitFor(last).tap()
        see("opened: Item 120 #2")
    }

    private func goThreeDeep() {
        open("swiftui-stack")
        for level in 1...3 {
            tap("Go deeper")
            waitFor(app.navigationBars["Level \(level)"])
            see("depth: \(level) #\(level)")
        }
    }

    func testThreeDeepAndBackOneByOne() {
        goThreeDeep()
        for level in [2, 1, 0] {
            app.navigationBars.buttons.element(boundBy: 0).tap()
            waitFor(app.navigationBars["Level \(level)"])
            see("depth: \(level) #\(6 - level)")
        }
    }

    func testBackToTheStart() {
        goThreeDeep()
        tap("Back to the start")
        waitFor(app.navigationBars["Level 0"])
        see("depth: 0 #4")
    }
}

final class SwiftUISheetsUITests: ScreenTestCase {
    func testConfirmationDialog() { checkColors("swiftui-dialog") }
    func testConfirmInASheet() { checkTwice("swiftui-sheet", "Show details", "Confirm", says: "confirmed") }
    func testFullScreenCover() { checkTwice("swiftui-cover", "Open", "Close", says: "closed") }

    func testAlertWithATextField() {
        open("swiftui-alert")
        tap("Rename")
        waitFor(app.alerts.textFields.firstMatch).tap()
        app.alerts.textFields.firstMatch.typeText("Tide")
        app.alerts.buttons["Save"].tap()
        see("renamed: Tide #1")
        waitUntilGone(app.alerts.firstMatch)
        tap("Rename")
        waitFor(app.alerts.buttons["Cancel"]).tap()
        see("canceled #2")
    }

    func testDragASheet() {
        open("swiftui-sheet")
        tap("Show details")
        drag(app.staticTexts["size: medium"], by: -300)
        drag(app.staticTexts["size: large"], by: 600)
        see("swiped away #1")
    }

    func testPopover() {
        open("swiftui-popover")
        tap("Style", "Bold")
        see("popover closed #2")
        waitUntilGone(app.buttons["Bold"])
        tap("Style")
        waitFor(app.buttons["Bold"])
        tapOutside()
        see("popover closed #3")
    }

    func testInsertAndRemove() {
        open("swiftui-insertion")
        tap("Add", "Add")
        see("added: 2 #2")
        tap("Remove 1")
        see("removed: 1 #3")
        waitUntilGone(app.buttons["Remove 1"])
        tap("Remove 2")
        see("removed: 2 #4")
    }

    func testMatchedGeometry() {
        open("swiftui-matched")
        for n in 0...1 {
            tap("Open card")
            see("opened #\(2 * n + 1)")
            waitUntilGone(app.buttons["Open card"])
            tap("Close card")
            see("closed #\(2 * n + 2)")
            waitUntilGone(app.buttons["Close card"])
        }
    }

    func testAButtonBesideEndlessAnimations() {
        open("swiftui-pulse")
        for _ in 0..<3 { app.buttons["Stop"].tap() }
        see("stopped #3")
    }
}

final class SwiftUITouchesUITests: ScreenTestCase {
    func testContextMenu() { checkContextMenu("swiftui-context-menu") }
    func testDrag() { checkDrag("swiftui-drag") }
    func testDoubleTapAndSingleTap() { checkDoubleTap("swiftui-double-tap") }

    func testLongPress() {
        open("swiftui-long-press")
        app.staticTexts["Hold me"].tap()
        for n in 1...2 {
            app.staticTexts["Hold me"].press(forDuration: 1.5)
            see("held #\(n)")
        }
    }
}
