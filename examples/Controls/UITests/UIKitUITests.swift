import XCTest

final class UIKitControlsUITests: ScreenTestCase {
    func testMenu() { checkMenu("uikit-menu") }
    func testSlider() { checkSlider("uikit-slider") }
    func testStepper() { checkStepper("uikit-stepper") }

    func testMenuOnABarButton() {
        open("uikit-menu")
        tap("Sort", "Date")
        see("picked: Date #1")
        tap("Sort", "Name")
        see("picked: Name #2")
    }

    func testSegments() {
        open("uikit-segmented")
        tap("Week")
        see("shown: Week #1")
        tap("Month")
        see("shown: Month #2")
        XCTAssertTrue(app.buttons["Month"].isSelected)
    }

    func testPickerWheel() {
        open("uikit-picker")
        for (n, size) in [(1, "Large"), (2, "Small")] {
            app.pickerWheels.firstMatch.adjust(toPickerWheelValue: size)
            tap("Order")
            see("ordered: \(size) #\(n)")
        }
    }

    func testCompactDatePicker() {
        open("uikit-date")
        waitFor(app.datePickers.buttons.firstMatch).tap()
        waitFor(button("CONTAINS", "March 18")).tap()
        tapOutside()
        see("day: 18 #1")
        waitUntilGone(button("CONTAINS", "March 18"))
    }

    func testKeyboardWithAToolbar() {
        open("uikit-keyboard")
        app.textFields["Message"].tap()
        app.textFields["Message"].typeText("Hello")
        tap("Send")
        see("sent: Hello #1")
        tap("Done")
        see("done typing #2")
        waitUntilGone(app.keyboards.firstMatch)
        tap("Send")
        see("sent: Hello #3")
    }

    func testSecureField() {
        open("uikit-secure")
        app.secureTextFields["Password"].tap()
        app.secureTextFields["Password"].typeText("tide42")
        tap("Sign in")
        see("signed in with 6 letters #1")
        tap("Show")
        see("shown #2")
        XCTAssertEqual(waitFor(app.textFields.firstMatch).value as? String, "tide42")
    }

    func testTextView() {
        open("uikit-textview")
        app.textViews["note"].tap()
        app.textViews["note"].typeText("One\nTwo\n")
        tap("Count")
        see("2 lines, last: Two #1")
        app.textViews["note"].typeText("Six")
        tap("Count")
        see("3 lines, last: Six #2")
    }

    func testBadgeOnATab() {
        open("uikit-tabs")
        tap("New message", "New message")
        see("arrived #2")
        let badge = app.tabBars.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Messages' AND value BEGINSWITH '2'")).firstMatch
        waitFor(badge).tap()
        tap("Mark as read")
        see("read #1")
        waitUntilGone(badge)
        app.tabBars.buttons["Home"].firstMatch.tap()
        see("arrived #2")
    }
}

final class UIKitListsUITests: ScreenTestCase {
    func testSwipeActions() { checkSwipeActions("uikit-swipe") }
    func testPullToRefresh() { checkRefresh("uikit-refresh") }
    func testPagesBySwipe() { checkPages("uikit-pages") }

    func testDeleteInEditMode() {
        open("uikit-edit")
        tap("Edit")
        waitFor(button("BEGINSWITH", "Remove Bread")).tap()
        tap("Delete")
        see("deleted: Bread #1")
        waitUntilGone(app.staticTexts["Bread"])
        tap("Done")
        waitUntilGone(button("BEGINSWITH", "Remove"))
        row("Cheese").tap()
        see("opened: Cheese #2")
    }

    func testReorder() {
        open("uikit-edit")
        tap("Edit")
        waitFor(button("BEGINSWITH", "Reorder Apples"))
            .press(forDuration: 0.6, thenDragTo: button("BEGINSWITH", "Reorder Cheese"), withVelocity: .slow, thenHoldForDuration: 0.5)
        see("moved: Apples #1")
        XCTAssertGreaterThan(app.staticTexts["Apples"].frame.minY, app.staticTexts["Bread"].frame.minY)
    }

    func testSearchWithScopes() {
        open("uikit-search")
        app.searchFields.firstMatch.tap()
        app.searchFields.firstMatch.typeText("ar")
        waitUntilGone(app.staticTexts["Banana"])
        XCTAssertTrue(app.staticTexts["Carrot"].exists)
        tap("Fruit")
        waitUntilGone(app.staticTexts["Carrot"])
        row("Pear").tap()
        see("opened: Pear #1")
        tap("Vegetables")
        waitFor(row("Parsnip")).tap()
        see("opened: Parsnip #2")
    }

    func testCarousel() {
        open("uikit-carousel")
        let last = app.staticTexts["Item 40"]
        waitFor(app.staticTexts["Item 1"]).tap()
        see("opened: Item 1 #1")
        for _ in 0..<20 where !last.isHittable { app.collectionViews["strip"].swipeLeft() }
        waitFor(last).tap()
        see("opened: Item 40 #2")
    }

    func testPagesByPageControl() {
        open("uikit-pages")
        for (side, page) in [(0.95, 2), (0.95, 3), (0.05, 2)] {
            waitFor(app.pageIndicators.firstMatch).coordinate(withNormalizedOffset: CGVector(dx: side, dy: 0.5)).tap()
            waitFor(app.pageIndicators.matching(NSPredicate(format: "value BEGINSWITH %@", "page \(page)")).firstMatch)
        }
    }

    func testNestedScrolling() {
        open("uikit-nested")
        let chip = app.buttons["Chip 12"], bottom = app.buttons["Bottom"]
        for _ in 0..<8 where !chip.isHittable { app.scrollViews.scrollViews.firstMatch.swipeLeft() }
        chip.tap()
        see("tapped: Chip 12 #1")
        for _ in 0..<8 where !bottom.isHittable { app.swipeUp() }
        bottom.tap()
        see("tapped: Bottom #2")
    }
}

final class UIKitSheetsUITests: ScreenTestCase {
    func testActionSheet() { checkColors("uikit-actionsheet") }
    func testConfirmInASheet() { checkTwice("uikit-sheet", "Show details", "Confirm", says: "confirmed") }
    func testFullScreenCover() { checkTwice("uikit-cover", "Open", "Close", says: "closed") }
    func testCustomTransition() { checkTwice("uikit-transition", "Open card", "Buy", says: "bought") }

    func testAlertWithATextField() {
        open("uikit-alert")
        tap("Rename")
        waitFor(app.alerts.textFields.firstMatch).typeText("Tide")
        app.alerts.buttons["Save"].tap()
        see("renamed: Tide #1")
        tap("Rename")
        waitFor(app.alerts.buttons["Cancel"]).tap()
        see("canceled #2")
    }

    func testTwoAlertsOneAfterTheOther() {
        open("uikit-two-alerts")
        tap("Delete all")
        waitFor(app.alerts["Delete all?"].buttons["Continue"]).tap()
        waitFor(app.alerts["Really?"].buttons["Continue"]).tap()
        see("deleted all #2")
        waitUntilGone(app.alerts.firstMatch)
    }

    func testDragASheet() {
        open("uikit-sheet")
        tap("Show details")
        drag(app.staticTexts["size: medium"], by: -300)
        drag(app.staticTexts["size: large #1"], by: 600)
        see("swiped away #1")
    }

    func testPopover() {
        open("uikit-popover")
        tap("Style", "Bold")
        see("style: Bold #1")
        tap("Style")
        waitFor(app.buttons["Bold"])
        tapOutside()
        see("swiped away #2")
    }

    func testAButtonThatSlidesIn() {
        open("uikit-slide-in")
        for n in 1...2 {
            tap("Start", "Continue")
            see("continued #\(n)")
            waitUntilGone(app.buttons["Continue"])
        }
    }

    func testAToastOverAButton() {
        open("uikit-toast")
        tap("Save")
        see("saved #1")
        see("All saved")
        waitUntilGone(app.staticTexts["All saved"])
        tap("Next")
        see("next #2")
    }
}

final class UIKitTouchesUITests: ScreenTestCase {
    func testContextMenu() { checkContextMenu("uikit-context-menu") }
    func testPan() { checkDrag("uikit-pan") }
    func testDoubleTapAndSingleTap() { checkDoubleTap("uikit-double-tap") }

    func testAControlWithItsOwnTouches() {
        open("uikit-custom-control")
        for _ in 0..<3 { app.buttons["Like"].tap() }
        see("liked #3")
        app.buttons["Like"].press(forDuration: 1.5)
        see("loved #4")
    }

    func testPinch() {
        open("uikit-pinch")
        app.staticTexts["Map"].pinch(withScale: 2, velocity: 2)
        see("bigger #1")
        app.staticTexts["Map"].pinch(withScale: 0.5, velocity: -2)
        see("smaller #2")
    }
}
