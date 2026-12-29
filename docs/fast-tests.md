# Writing UI tests that are fast and don't flake

For whoever writes XCUITests or makes slow ones faster, with ios-slim or without it. It applies to SwiftUI and UIKit, and to a React Native or Flutter
app that is tested with XCUITest. Where ios-slim does something for you, it says so.

The numbers are from one small demo app and one private SwiftUI app. Read them as sizes, not as promises: [evidence.md](evidence.md) says how each was
measured.

The largest savings come first. If a test already fails now and then, go to [fixing flakes](#finding-what-is-slow-and-fixing-flakes).

## Start over instead of launching the app

`XCUIApplication.launch()` costs about 6 s even for an empty app, mostly XCTest's own setup. In the demo, starting over cut 13 tests from 90 to 24 s.
In the private app a test's start went from ~6 s to 0.44 s.

**With ios-slim:** copy `kit/SlimReset.swift` into your app. Your tests keep calling `app.launch()`. If the app is already running on a test's first
launch, ios-slim closes sheets, gives it the new launch arguments and environment, and calls your reset. This needs `DEBUG`.

In SwiftUI, put it on the root view. The root view's `@State` is fresh afterwards and its `.task` runs again. A store that you pass in is the same
object as before, so reset it yourself:

```swift
WindowGroup {
    RootView()
        .slimResets { await store.reset() }
}
```

Where UIKit owns the window (also with SwiftUI in it, in React Native and in Flutter), call `SlimReset.listen { ... }` from the scene or app delegate
instead, never both. Rebuild the root view controller there, as the
example in the file does, or call your JS or Dart reset over a bridge or method channel.

**Without ios-slim:** keep one `XCUIApplication` running for a whole class, and call a debug reset from `setUp()`, through a URL or a hidden button.

**Your tests are only as separate as your reset is complete.** `App.init` and the app delegate don't run again. Wait for saves and tasks that are
still going, then clear singletons, caches, the keychain, files and saved `UserDefaults`. Read launch arguments when you need them. A `static let` or
a global keeps the first test's values.

- **To find tests that need an earlier test:** `ios-slim test --backwards` runs each UI test class from its last test. In the private app it caught 9
  of 305 tests, and 7 of them leaned on an earlier one.
- **To see whether the reset is at fault:** `ios-slim test --without session` launches the app for each test.
- **To test a real launch:** launch a second time in the test, or call `app.terminate()` before `launch()`.

The report says how many tests started over only if ios-slim tried a reset. Too few, or no count?
See [troubleshooting](troubleshooting.md#the-app-is-launched-for-each-test-though-you-use-slimreset).

## Start in the state the test is about

Tapping through login, onboarding or forms costs seconds, and each step can fail for a reason that isn't yours. Pass launch arguments, and read them
in the app inside `#if DEBUG`:

```swift
let app = XCUIApplication()
app.launchArguments = ["-books", "3", "-tab", "settings", "-noPermissionPrompts"]
app.launch()
```

`UserDefaults.standard.string(forKey: "books")` reads a `-books 3` pair. In React Native or Flutter, pass on `ProcessInfo.processInfo.arguments`
through initial properties or a method channel. Useful ones: the account, the first tab, how much data, "fail the next save".

**Keep permission alerts out of tests.** iOS draws them outside your app. Each tap then waits up to 60 s, and the alert outlives the app and covers
the next test. Don't ask for permission under a launch argument, unless the test is about that question.

**Type only what the test checks.** Wait for the field and tap it before `typeText`, which fails when nothing has the focus.

## Turn animations off

After each tap XCTest waits until UIKit's animations report their end, and sometimes that report never comes. Without animations the demo's tests took
90 s instead of 105 s, and 26 s instead of 42 s when the app also starts over.

- **With ios-slim:** set `"animations": "off"` in `.ios-slim.json`, or pass `--animations off`. Without it, call `UIView.setAnimationsEnabled(false)`
  under a launch argument.
- **SwiftUI's own animations** need this on the root view as well. It follows UIKit's switch, so it does nothing for your users:

```swift
RootView().transaction {
    guard !UIView.areAnimationsEnabled else { return }
    $0.animation = nil
    $0.disablesAnimations = true
}
```

**Drag slowly.** SwiftUI guesses from the speed where a drag will end. At 1,200 points a second about one drag in nine of the private app's went a
place too far, and holding longer at the end didn't help. At 500 none of 40 did.

**Your own pauses stay.** Neither switch reaches a timer or a display link. When the private app's own pauses became brief under a launch argument,
one class went from 225 to 182 s.

Stop animations without an end, such as pulsing dots, in every kind of app. XCTest may never see it go idle.

## Wait for what you need, never `sleep`

A `sleep` costs its whole time in every run and still fails on a busy Mac. A timeout of 10 s costs nothing once the element is there. XCTest's
`waitForExistence` looks about once a second. ios-slim makes it and `waitForNonExistence` look as soon as the screen changes.

**Wait for each element you read.** `.exists`, `.label` and `.count` don't wait for an element to appear. Right after a wait for something else,
or after a tap, the rest of the screen may not be there yet. With ios-slim a wait for what is already there costs one look.

**Turn a wait for a value into a wait for an element.** `XCTNSPredicateExpectation` looks once a second, and ios-slim doesn't change that. Put the
value in the query:

```swift
let count = app.staticTexts.matching(NSPredicate(format: "identifier == %@ AND label == %@", "count", "3 books")).firstMatch
XCTAssertTrue(count.waitForExistence(timeout: 10))
```

**Don't wait for something that shouldn't come.** `XCTAssertFalse(x.waitForExistence(timeout: 10))` takes 10 s whenever it passes.
`a.waitForExistence(timeout: 15) || b.exists` takes 15 s when only `b` is there. One class that did this twice took a tenth of the private app's time.
Later, 34 s of each run were still time-outs that ran in full every time. Wait for a sign that loading is over, then look once. If a screen has no
such sign, add one: people wait for it too.

```swift
XCTAssertTrue(app.staticTexts["noBooks"].waitForExistence(timeout: 10))
XCTAssertFalse(app.buttons["book-0"].exists)
```

**Set `continueAfterFailure = false`.** Otherwise every step after a missing element waits for its own timeout.

## Look at the screen as few times as you can

A look costs the app 30 to 50 ms. Each read of `label`, `value`, `frame` or `isHittable` is another look, so keep a value that you need twice.

**Use accessibility identifiers,** not labels that are translated or come from data: `accessibilityIdentifier` in SwiftUI and UIKit, `testID` in React
Native, `Semantics(identifier:)` in Flutter. The traps:

- An identifier on a SwiftUI `Section` or `Group` hides those of the views inside it. Put it on the row.
- Text fields in an alert ignore identifiers. Find them by placeholder.
- Buttons in a confirmation dialog, and tab bar buttons just after a launch, can match twice. Use `.firstMatch`.
- A tap on a toggle in a SwiftUI `Form` hits its label. Tap near the right edge:
  `toggle.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()`.

**Ask `.firstMatch.exists`.** Plain `.exists` reads the whole screen in case there is a second match: 44 ms against 14 ms on average. ios-slim does
this for you.

**Read a list with one snapshot.** `allElementsBoundByIndex` with a read for each row looks at the screen once per row:

```swift
@MainActor
func labels(in element: XCUIElement, identifierPrefix: String) throws -> [String] {
    func walk(_ node: XCUIElementSnapshot) -> [String] {
        (node.identifier.hasPrefix(identifierPrefix) ? [node.label] : []) + node.children.flatMap(walk)
    }
    return walk(try element.snapshot())
}
```

Assert how many rows there are before you check their order: an empty list is sorted. Keep the lists in test data short, so that nothing has to
scroll.

## Taps, sheets and scrolling

**Tap once, when the button is still.** A tap on a sliding button is lost. ios-slim checks the tap point. Without it, pause 0.3 s
after your own fast wait. Don't tap twice, and don't read `frame` in a loop: [both were tried](lessons.md#what-didnt-work).

**After closing a sheet, wait until the screen behind it can be hit.** The sheet's button goes just before its window does. Six tests failed because
they asked `isHittable` only once.

```swift
extension XCUIElement {
    func waitUntilHittable(timeout: TimeInterval = 5) -> Bool {
        let end = Date().addingTimeInterval(timeout)
        while !(exists && isHittable) {
            if Date() > end { return false }
            RunLoop.current.run(until: Date().addingTimeInterval(0.1))
        }
        return true
    }
}
```

**Look for an alert's button in the alert:** `app.alerts.buttons["Remove it"]`. A button behind it may have the same name.

**Swipe before you wait for a row far down.** A lazy list makes only the rows near the screen, so a wait for a distant one always times out:

```swift
XCTAssertTrue(app.buttons["book-0"].waitForExistence(timeout: 10))
let row = app.buttons["book-39"]
for _ in 0..<8 where !row.exists { app.swipeUp() }
XCTAssertTrue(row.waitForExistence(timeout: 3))
```

A swiped list coasts for ~2 s, and XCTest waits. ios-slim moves it near where it would stop. If the exact place matters, drag with
`thenHoldForDuration: 0.1`. Scroll a row clear of a floating tab bar before you tap it. To close a page with a drag, begin with 16 slow points and a
rest: XCTest's fast drag closed it 0 of 12 times, this 12 of 12.

## Test data and a backend for each simulator

**Every test makes what it reads.** Which classes share a simulator, and in what order, changes from run to run.

**Give each simulator its own backend if tests write to one.** Two simulators on one database overwrite each other's rows. If you can't, set
`"lanes": 1`. In `.ios-slim.json`:

```json
{
  "scheme": "App",
  "lane": {"up": "scripts/lane-up.sh", "down": "scripts/lane-down.sh", "idle": 1800},
  "request": "scripts/test-data.sh"
}
```

- **`up`** runs while the simulator boots, so don't call `simctl` in it. It gets `$IOS_SLIM_LANE` (1, 2, …) and `$SIM_UDID`. What it appends to the
  file `$IOS_SLIM_ENV`, such as `API_URL=http://127.0.0.1:54001`, is in the environment of the app and the tests. Read it there: a
  unit test that runs inside the app gets no launch arguments, and would quietly use the default backend. `up` has to be safe to run again, on a
  backend that another branch may have left there.
- **`down`** runs when this project hasn't used the lane for `idle` seconds, 1800 if you don't say.
- **`request`** is for a test that needs something done on the Mac in the middle. This is rare. Copy `kit/SlimHost.swift` into the UI test target and
  call `try slimHost("load", "three-books")`. It takes ~0.3 s and what your command takes. If the command fails, the run fails. For one that takes
  longer than 15 s pass `timeout:`, and longer than 30 s raise `"silence"` too.

## What a UI test should cover

UI tests are the slowest place to check logic. Use them for what only they can show: each screen opens, shows data, and Back works; each main flow,
once; and a screen that can't be dismissed has a way out when saving fails.

Leave sorting, filters, validation, permissions and math to unit or backend tests, with one UI test that the result reaches the screen. See a new test
fail before you trust it. If you fold tests into others, [check that they still catch bugs](lessons.md#how-to-make-a-suite-faster).

## Finding what is slow, and fixing flakes

`ios-slim test --costs` prints calls, seconds and their share of `all`:

| A large share of | Means |
|---|---|
| `launch` | The app is launched in each test. Let it start over |
| `wait-pauses` | Tests wait for the app: the network, a delay, the backend |
| `exists-no` | Looks for what isn't there: waits for absence, or loops that scroll |
| `label`, `value`, `frame`, `count` | A read per row. Take one `snapshot()` |
| `tap`, `typeText`, `swipeUp` | Too many steps. Start closer to the end |
| `idle` | The app doesn't settle. Turn animations off, or look at the main thread |

From your project, `~/ios-slim/bench/where.py .ios-slim/runs/RUN` breaks down the time by step. Replace `RUN` with the folder name from `run:`.
A run names up to eight tests that took over 20 s; `-v` prints every test's time, and `result.json` has them. Split a long class, so that the run
doesn't wait for it at the end. Once `--backwards` passes, try `--share tests`. It shares whole classes instead with `--repeat` or several
configurations of a target.

**For a flaky test:**

1. Read the text file after `on the screen then:`, and look at the `.png` beside it, before you run anything again. The text
   lists hidden elements too.
2. Measure how often it fails: `ios-slim test Target/Class/test --repeat 20`. The summary says `N of all 20 rounds failed` if all 20 ran.
3. Find out [whether it is ios-slim](troubleshooting.md#is-it-ios-slim).
4. Fix the cause: a screen that moves, data left behind, a missing wait, or a bug in the app. Don't add a sleep or a retry.
5. Run it more often than its failure rate asks for. A test that fails 1 time in 20 passes 15 in a row nearly half the time.
