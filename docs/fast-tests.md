# Writing UI tests that are fast and don't flake

This applies to ordinary XCUITest in any iOS project (SwiftUI, UIKit, React Native, or Flutter iOS hosts), with or without ios-slim. Where ios-slim handles something for you, it says so.

Numbers come from [evidence.md](evidence.md): the demo app (four runs each) and one private SwiftUI suite (~250–300 tests, mostly one run per side on an M1 Max). Read them as orders of magnitude, not promises.

## The short version

1. Let the app start over between tests instead of launching it again (~6 s to 0.4–1 s per test).
2. Start in the state the test is about using launch arguments. Don't tap your way there.
3. Turn animations off unless the test checks one (up to 39% less test time).
4. Wait for the element you need, never `sleep`.
5. Find elements by accessibility identifier and look at the screen as few times as you can (30–50 ms each).
6. Give each test its own data. Never rely on what an earlier test left behind.
7. Check rules in unit tests. Use UI tests to prove the screen is wired up.

## Start over instead of launching the app

`XCUIApplication.launch()` costs about 6 s even for an empty app, mostly XCTest setup. In the demo app, starting over between tests cut 13 tests from 90 s to 24 s (84% below stock 148 s). In the private suite it dropped a test's start from ~6 s to ~1 s, and later 0.44 s.

**With ios-slim:** copy `kit/SlimReset.swift` into your app. Your tests keep calling `app.launch()`. On each test's first launch, ios-slim closes open sheets, passes the new launch arguments and environment to the running app, and calls your reset ([how-it-works.md](how-it-works.md)). Only `#if DEBUG` builds include it.

In SwiftUI, attach it to the root view (its `@State` resets and `.task` runs again; any store passed in must be reset inside the closure):

```swift
WindowGroup {
    RootView()
        .slimResets { await store.reset() }
}
```

In UIKit, or a React Native or Flutter iOS host, call `SlimReset.listen { ... }` from the scene or app delegate: rebuild the root view controller, or trigger your JS/Dart reset over a bridge or method channel.

**Without ios-slim:** keep one `XCUIApplication` alive across a class and trigger a debug reset route or hidden button in `setUp()`.

**Trade-off and traps:** starting over does not rerun `App.init` or the app delegate, and isolation is only as good as your reset. Wait for in-flight saves or tasks to finish first, then clear singletons, caches, the keychain, files, and saved `UserDefaults`. Read launch arguments and environment when needed, never into a `static let` or global (those keep the first test's values).

- Find tests that rely on an earlier test: `ios-slim test --backwards` runs each UI test class from its last test (caught 9 of 305 tests on the first try; 7 leaned on an earlier test).
- Check whether a failure is a reset leak: `ios-slim test --without session` launches fresh for each test.
- A second `launch()` in one test, or a `launch()` after `app.terminate()`, is always a real relaunch.

## Start in the state the test is about

Tapping through login, onboarding, or forms costs seconds and adds unrelated failure points. Pass launch arguments instead, guarded by `#if DEBUG`:

```swift
let app = XCUIApplication()
app.launchArguments = ["-books", "3", "-tab", "settings", "-noPermissionPrompts"]
app.launch()
```

A `-key value` pair is also readable via `UserDefaults.standard.string(forKey: "key")`. In React Native or Flutter hosts, forward `ProcessInfo.processInfo.arguments` through initial properties or a method channel. Useful flags: account, starting tab, data size, fake camera/microphone, "fail the next save", and no permission prompts.

**Keep system permission alerts out of tests.** iOS draws them outside your app; XCTest then waits up to 60 s per tap, and an alert outlives the app for the next test. Skip requesting permissions under a launch argument unless the test is specifically about the prompt. See [troubleshooting.md](troubleshooting.md#stalls).

**Type only what the test checks.** Tap and wait for the field before `typeText` (it fails when nothing has focus).

## Turn animations off

XCTest waits for UIKit animations to report completion after taps, and sometimes that report never arrives ([how-it-works.md](how-it-works.md)). Turning UIKit animations off cut the demo app's test time from 105 s to 90 s (and from 42 s to 26 s with starting over: 39% less).

- **With ios-slim:** set `"animations": "off"` in `.ios-slim.json` (or `--animations off`). Without ios-slim, call `UIView.setAnimationsEnabled(false)` under a launch argument.
- **SwiftUI** needs its own transaction line on the root view:

```swift
RootView().transaction {
    guard ProcessInfo.processInfo.arguments.contains("-noAnimations") else { return }
    $0.animation = nil
    $0.disablesAnimations = true
}
```

In React Native or Flutter hosts, disable test transitions from the same launch argument. Stop endless animations (pulsing dots, spinners) in every stack, or XCTest may never see the app go idle.

## Wait for what you need, never `sleep`

A `sleep` pays its full duration every run and still fails under load (four busy simulators made tests ~1.2× slower than two). A generous timeout (10 s) costs nothing once the element appears.

XCTest's `waitForExistence` polls about once a second; ios-slim replaces `waitForExistence` and `waitForNonExistence` to check as soon as the screen changes ([how-it-works.md](how-it-works.md)).

**Turn a value wait into an element wait.** `XCTNSPredicateExpectation` polls once a second and ios-slim doesn't replace it. Ask for the value inside a query instead:

```swift
let count = app.staticTexts.matching(NSPredicate(format: "identifier == %@ AND label == %@", "count", "3 books")).firstMatch
XCTAssertTrue(count.waitForExistence(timeout: 10))
```

**Wait for a positive sign before checking absence.** `XCTAssertFalse(x.waitForExistence(timeout: 10))` and `a.waitForExistence(timeout: 15) || b.exists` burn the entire timeout on passing runs. One class doing the latter twice was a tenth of the private suite's test time. Wait for a "done loading" element first, then check `.exists`:

```swift
XCTAssertTrue(app.staticTexts["noBooks"].waitForExistence(timeout: 10))
XCTAssertFalse(app.buttons["book-0"].exists)
```

If a screen has no such sign, add one; users waiting for it benefit too.

**Set `continueAfterFailure = false`.** Otherwise every step after a missing element burns its own timeout and adds noise.

## Look at the screen as few times as you can

Each accessibility query cost the app ~33 ms and a full snapshot ~48 ms. Every read of `label`, `value`, `frame`, or `isHittable` triggers another look, so store the value in a constant if you need it twice.

**Use accessibility identifiers**, not localized or data-driven labels (`accessibilityIdentifier` in SwiftUI/UIKit, `testID` in React Native, `Semantics(identifier:)` in Flutter). Common traps:

- An identifier on a SwiftUI `Section` or `Group` hides the identifiers of views inside it; put it on the row.
- Alert text fields ignore identifiers; match them by placeholder.
- Confirmation dialog buttons and post-launch tab bar buttons can match twice; use `.firstMatch`.
- Tapping a SwiftUI `Form` toggle hits its label; tap near the right edge (`toggle.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()`).

**Prefer `.firstMatch.exists` for existence checks.** Plain `.exists` scans the whole tree to verify uniqueness (44 ms average vs 14 ms for `.firstMatch.exists`). ios-slim does this automatically for `exists`, while taps still fail on duplicate matches.

**Read a whole list with one snapshot.** Mapping over `allElementsBoundByIndex` looks at the screen once per row:

```swift
@MainActor
func labels(in element: XCUIElement, identifierPrefix: String) throws -> [String] {
    func walk(_ node: XCUIElementSnapshot) -> [String] {
        (node.identifier.hasPrefix(identifierPrefix) ? [node.label] : []) + node.children.flatMap(walk)
    }
    return walk(try element.snapshot())
}
```

Always assert a minimum row count before checking sort order (an empty list passes "is sorted"). Switching a list-sorting class to one snapshot cut it from 103 s to 65 s (alongside faster waits and the speed library, not measured apart). Keep fixture lists short (`-books 3`) so nothing needs scrolling and snapshots stay small.

## Taps, sheets and scrolling

**Tap once when the screen is still.** A tap on a sliding button is lost. Don't double-tap, poll `frame` before tapping (slowed the private suite by 27%), or add fixed pauses ([lessons.md](lessons.md)). After a wait, ios-slim asks the app when nothing is moving, waits up to 3 s for a covered button to clear, and retries taps the app reports as lost ([how-it-works.md](how-it-works.md)). Because ios-slim lets a test continue once the app handles a tap, a late XCTest error fails at the end of the test with `a tap failed: …`.

**After closing a sheet, wait until the screen behind is hittable.** A sheet's button vanishes just before its window does (6 tests failed on a single `isHittable` check):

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

Scope alert taps to the alert (`app.alerts.buttons["Remove it"]`) so they don't hit a matching button behind it.

**Swipe before waiting for off-screen rows.** Lazy lists only build rows near the viewport, so waiting for a distant row always times out:

```swift
let row = app.buttons["book-39"]
for _ in 0..<8 where !row.exists { app.swipeUp() }
XCTAssertTrue(row.waitForExistence(timeout: 3))
```

In stock XCTest, swipes coast ~2 s while XCTest waits (ios-slim moves the list straight to its end). When exact position matters, drag with `thenHoldForDuration: 0.1` so it doesn't coast. Scroll rows clear of floating tab bars before tapping. A drag that dismisses a page needs a slow 16-point start and rest; XCTest's full-speed flick closed it 0 of 12 times vs 12 of 12 with the slow start ([lessons.md](lessons.md)).

## Test data and a backend for each simulator

**Every test must create what it reads.** Class assignment and order change across runs; moving to two simulators broke four classes that had relied on earlier ones for weeks.

**Isolate writable backends per simulator.** Two simulators sharing a database overwrite each other's rows. Configure `lane` in `.ios-slim.json`:

```json
{
  "scheme": "App",
  "lane": {"up": "scripts/lane-up.sh", "down": "scripts/lane-down.sh", "idle": 1800},
  "request": "scripts/test-data.sh"
}
```

`lane.up` runs while the simulator boots (don't call `simctl` inside it), receives `$IOS_SLIM_LANE` (1, 2, …) and `$SIM_UDID`, and writes `KEY=value` lines to `$IOS_SLIM_ENV` (injected into both app and tests, e.g. `API_URL=http://127.0.0.1:$((54000 + IOS_SLIM_LANE))`). Make it safe to re-run and verify schema if a backend stayed warm from another branch. `lane.down` runs after `idle` seconds unused (default 1800).

**Ask the Mac to load data mid-test with `request` (rarely needed).** Copy `kit/SlimHost.swift` into the UI test target and call `try slimHost("load", "three-books")` (~0.3 s; inherits the lane's environment). A failed command fails the whole run. Pass `timeout:` if it exceeds 15 s, and raise `silence` in `.ios-slim.json` if it exceeds 30 s.

**Vacuum restored Postgres test databases.** One `VACUUM (ANALYZE)` after loading dropped text searches from 220–310 ms to 10–30 ms.

## What a UI test should cover

UI tests are the slowest place to check logic. Use them for wiring only: each screen opens, shows data, and Back works (tap every link once); main flows once each; un-dismissible screens have a way out when saving fails.

Leave sorting, filtering, validation, search ranking, permissions, and math to unit or backend tests, with one UI test proving the result reaches the screen. Folding 9 duplicate-path UI tests into others saved ~30 s by estimate; against 11 planted bugs, both suites caught 9, only the folded suite caught a 10th, and neither caught an empty-list sort bug. Always watch a new test fail before trusting it.

## Finding what is slow, and fixing flakes

Run `ios-slim test --costs` to see calls, seconds, and share of `all`:

| Row | What a large share means |
|---|---|
| `launch` | Many ~6 s launches: app isn't starting over (see above) |
| `wait-pauses` | Tests waiting on the app: check network, delays, backend |
| `exists-no` | Checks for missing elements: absence waits or scroll loops |
| `label`, `value`, `frame`, `count` | Per-row property reads: switch to one `snapshot()` |
| `tap`, `typeText`, `swipeUp` | Too many steps: start closer with launch arguments |
| `idle` | App won't settle: turn animations off or check main thread |

For step-level detail, run `bench/where.py .ios-slim/runs/<run>`. Tests over 20 s are listed at the end of every run; `-v` prints every test's time, and `result.json` has the data. Split long classes so one class doesn't hold up the end of a run (or try `--share tests` once `--backwards` passes).

**For a flaky test:**

1. Read the failure's screen text (`on the screen then:`) and `.png` before rerunning.
2. Measure how often it fails: `ios-slim test Target/Class/test --repeat 20` (prints `failed N of 20`).
3. Rule ios-slim out: rerun with `--without all` (and `--without all,slim` for services); see [troubleshooting.md](troubleshooting.md#is-it-ios-slim).
4. Fix the real cause (moving screen, leftover data, missing wait, or an app bug). Never add sleeps, blind retries, or artificial Mac load.
5. Verify with more consecutive passes than its failure rate (a 1-in-20 flake passes 15 straight nearly half the time; a 1-in-8 flake was verified with 40 straight).
