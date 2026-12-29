import XCTest

/// Several simulators, one list of classes. Every runner of a run is given every class and asks, as it comes to one, whether
/// another has taken it (`IOS_SLIM_QUEUE`, a folder: `order` lists the classes, longest first; a file in `taken`, named after a
/// class, says who has it). So none sits idle while there are classes left, however long they take that day.
///
/// `IOS_SLIM_SHARE=tests`: a runner goes over the list twice. With no class left to take, it helps with those still going, from
/// their last test. Then every test has a file in `taken` too, "Target.Class testName", and `tests` says which each class has.
/// `IOS_SLIM_BACKWARDS=1`: every class from its last test, which finds the tests that lean on an earlier one.
///
/// Another run can ask for one of this run's simulators: a file `yield-...` in the folder. The first runner to come to a new
/// class, or a new test if those are shared, takes the file away and takes nothing more, whichever it is: waiting for a
/// particular one takes much longer.
///
/// `ios-slim test` checks afterwards that every test of every class was run. Only `--without all` leaves this out, and then one
/// simulator runs everything.
@MainActor
enum Suites {
    private static var folder = Shared.environment["IOS_SLIM_QUEUE"].flatMap { $0.isEmpty ? nil : $0 }
    private static let me = Shared.environment["IOS_SLIM_WORKER"] ?? "1"
    private static let backwards = Shared.environment["IOS_SLIM_BACKWARDS"] == "1"
    private static var helps = Shared.environment["IOS_SLIM_SHARE"] == "tests"
    private static var place: [String: Int] = [:]   // each class's line in `order`
    private static var gaveWay = false
    private static var begun = false
    /// Classes this runner has run or helped with, and those it went past once because another had them.
    private static var ran: Set<String> = [], wentPast: Set<String> = []

    private typealias Perform = @convention(c) (AnyObject, Selector, XCTestRun) -> Void
    private static let selector = NSSelectorFromString("performTest:")

    static func install() {
        guard let method = Shared.method(XCTestSuite.self, "performTest:", "v24@0:8@16") else {
            print("ios-slim: can't share classes")
            return
        }
        if let queue = folder, !canClaim(in: queue) { folder = nil }
        if !canSort {
            unfit("XCTestSuite's mutableTests")
            if helps || backwards {
                helps = false
                print("ios-slim: can't change the order of tests")
            }
        }
        let order = folder.flatMap { try? String(contentsOfFile: $0 + "/order", encoding: .utf8) } ?? ""
        place = Dictionary(order.split(separator: "\n").enumerated().map { (String($1), $0) }, uniquingKeysWith: min)
        helps = helps && folder != nil && shareTests(unlike: method)
        let original = unsafeBitCast(method_getImplementation(method), to: Perform.self)
        let perform: @convention(block) (XCTestSuite, XCTestRun) -> Void = { suite, run in
            if !begun {
                begun = true
                XCTestObservationCenter.shared.addTestObserver(Observer.shared)
                announce(suite)
            }
            if let folder {
                if let name = name(of: suite) {
                    guard comes(to: suite, name, in: folder) else { return }
                } else { sort(suite) }
            }
            original(suite, selector, run)
        }
        method_setImplementation(method, imp_implementationWithBlock(perform))
    }

    /// If nothing can be written there, every simulator would run every class. `ios-slim test` then uses one.
    private static func canClaim(in folder: String) -> Bool {
        let trial = folder + "/taken/.trial-" + me, file = open(trial, O_CREAT | O_WRONLY, 0o644), error = errno
        guard file >= 0 else {
            print("ios-slim: can't write \(trial): \(String(cString: strerror(error)))")
            print("ios-slim: can't share classes")
            return false
        }
        close(file)
        unlink(trial)
        return true
    }

    /// Asks before each test too. False if this XCTest has no place to ask.
    private static func shareTests(unlike suites: Method) -> Bool {
        guard let method = Shared.method(XCTestCase.self, "performTest:", "v24@0:8@16"), method != suites else { return false }
        let original = unsafeBitCast(method_getImplementation(method), to: Perform.self)
        let perform: @convention(block) (XCTestCase, XCTestRun) -> Void = { test, run in
            if let folder, !takes(test, in: folder) { return }
            original(test, selector, run)
        }
        method_setImplementation(method, imp_implementationWithBlock(perform))
        return true
    }

    /// "Target/Class" of a suite that is one class's tests; nil for one that holds other suites.
    private static func name(of suite: XCTestSuite) -> String? { (suite.tests.first as? XCTestCase).map(className) }

    private static func className(of test: XCTestCase) -> String {
        let type = type(of: test), target = Bundle(for: type).bundleURL.deletingPathExtension().lastPathComponent
        return target + "/" + (NSStringFromClass(type).split(separator: ".").last ?? "")
    }

    /// "testThis" of "-[Target.Class testThis]".
    private static func testName(of test: XCTest) -> String {
        let name = test.name.drop { $0 != " " }.dropFirst()
        return (name.hasSuffix("]") ? name.dropLast() : name).replacingOccurrences(of: "/", with: ".")
    }

    /// Every class and how many tests it has, before any is run: `ios-slim test` checks them off afterwards.
    private static func announce(_ suite: XCTestSuite) {
        if let name = name(of: suite) { print("ios-slim: class \(name) \(suite.tests.count)") }
        else { suite.tests.forEach { ($0 as? XCTestSuite).map(announce) } }
    }

    // The order

    /// Whether `set` finds an object to replace: with anything else there it would raise an exception, in every run.
    private static let canSort: Bool = {
        if XCTestSuite.instancesRespond(to: NSSelectorFromString("setMutableTests:")) { return true }
        let stored = class_getInstanceVariable(XCTestSuite.self, "_mutableTests")
        return stored.flatMap(ivar_getTypeEncoding).map { String(cString: $0).hasPrefix("@") } == true
    }()

    private static func set(_ tests: [XCTest], in suite: XCTestSuite) {
        suite.setValue(NSMutableArray(array: tests), forKey: "mutableTests")
    }

    /// Longest first, and all of them twice if this runner helps. Only an order: without it everything still runs.
    private static func sort(_ suite: XCTestSuite) {
        // A runner that starts again after a crash can have a class with no tests left. Twice in the list, that ends the whole run.
        let left = suite.tests.filter { $0.testCaseCount > 0 }
        guard canSort, left.contains(where: { ($0 as? XCTestSuite).flatMap(name) != nil }) else { return }
        func line(_ test: XCTest) -> Int { (test as? XCTestSuite).flatMap(name).flatMap { place[$0] } ?? .max }
        let sorted = left.enumerated().sorted { (line($0.element), $0.offset) < (line($1.element), $1.offset) }.map(\.element)
        set(helps ? sorted + sorted : sorted, in: suite)
    }

    // Who runs what

    /// Whether there is anything to do here for this simulator in the class, the first or the second time past it.
    private static func comes(to suite: XCTestSuite, _ name: String, in folder: String) -> Bool {
        let file = name.replacingOccurrences(of: "/", with: "."), path = folder + "/taken/" + file
        guard helps else {
            if access(path, F_OK) != 0, gaveWay || givesWay(in: folder) { return false }
            guard claim(path) else { return false }
            if backwards, canSort { set(suite.tests.reversed(), in: suite) }
            return true
        }
        if gaveWay || givesWay(in: folder) || ran.contains(name) { return false }
        let tests = suite.tests.map(testName), list = folder + "/tests/" + file
        // Before the class is taken, so that whoever finds it taken finds its tests.
        if access(list, F_OK) != 0 { try? tests.joined(separator: "\n").write(toFile: list, atomically: true, encoding: .utf8) }
        if claim(path) {
            ran.insert(name)
            if backwards { set(suite.tests.reversed(), in: suite) }
            return true
        }
        if wentPast.insert(name).inserted { return false }   // the first time past it
        // Those it has itself count: a test that stalled is tried again, by a new runner.
        guard tests.contains(where: { [nil, me].contains(holder(of: path + " " + $0)) }) else { return false }
        ran.insert(name)
        print("ios-slim: helping with \(name)")
        set(suite.tests.reversed(), in: suite)
        return true
    }

    /// Whether this simulator is the one to run the test, when tests are shared.
    private static func takes(_ test: XCTestCase, in folder: String) -> Bool {
        let file = className(of: test).replacingOccurrences(of: "/", with: "."), path = folder + "/taken/" + file
        if gaveWay || givesWay(in: folder) {
            // What is left of its class is for another simulator.
            let tests = ((try? String(contentsOfFile: folder + "/tests/" + file, encoding: .utf8)) ?? "").split(separator: "\n")
            if holder(of: path) == me, tests.contains(where: { holder(of: path + " " + $0) == nil }) { unlink(path) }
            return false
        }
        return claim(path + " " + testName(of: test))
    }

    private static func givesWay(in folder: String) -> Bool {
        let asked = ((try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? []).filter { $0.hasPrefix("yield-") }
        gaveWay = asked.contains { unlink(folder + "/" + $0) == 0 }   // only one runner can take a file away
        if gaveWay { print("ios-slim: gave way") }
        return gaveWay
    }

    private static func holder(of path: String) -> String? { try? String(contentsOfFile: path, encoding: .utf8) }

    /// True if this simulator has it, now or from before its runner was restarted.
    private static func claim(_ path: String) -> Bool {
        let file = open(path, O_CREAT | O_EXCL | O_WRONLY, 0o644), error = errno
        if file < 0, error == EEXIST { return holder(of: path) == me }
        guard file >= 0 else {
            // A name too long for a file, a full disk: every simulator runs that test, which is better than none.
            print("ios-slim: can't take \(path) (\(String(cString: strerror(error)))): it may run on every simulator")
            return true
        }
        write(file, me, me.utf8.count)
        close(file)
        return true
    }
}

/// The first failure in a test writes what was on the screen, as text and as a picture, so one failed run shows it instead
/// of needing another run with extra logging.
final class Observer: NSObject, XCTestObservation {
    nonisolated(unsafe) static let shared = Observer()
    private var recorded: Set<String> = []

    func testCaseWillStart(_ testCase: XCTestCase) {
        guard Thread.isMainThread else { return }
        MainActor.assumeIsolated { Session.isFresh = true }
        Taps.watched = true
        testCase.addTeardownBlock { @MainActor in
            Taps.failIfLate()
            Taps.watched = false   // the class's own tearDown() is still to come, and nobody asks after it
        }
    }

    func testCaseDidFinish(_ testCase: XCTestCase) {
        Taps.watched = false
        unsetenv("IOS_SLIM_ONE_TAP")
        let took = testCase.testRun?.totalDuration ?? 0
        guard Thread.isMainThread else { return }
        MainActor.assumeIsolated { Costs.report(took) }
    }

    func testCase(_ testCase: XCTestCase, didRecord issue: XCTIssue) {
        guard Thread.isMainThread else { return }
        // If a tap fails, XCTest may end the test with an exception, past the line that says the tap is over. A swipe in the teardown
        // would be hurried like a tap, and each look at a covered button take 3 s.
        (Taps.tapping, Taps.target) = (false, nil)
        guard let folder = Shared.environment["IOS_SLIM_FAILURES"] else { return }
        guard recorded.insert(testCase.name).inserted else { return }
        // All that a test's name can have stays, or two tests may get one file. The same in ios_slim/lane.py, `file_name`.
        let stem = testCase.name.replacingOccurrences(of: "[^A-Za-z0-9_\\u0080-\\U0010FFFF]+", with: ".", options: .regularExpression)
            .trimmingCharacters(in: ["."])
        let base = URL(fileURLWithPath: folder).appendingPathComponent(stem)
        try? FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
        MainActor.assumeIsolated {
            // A button tapped without effect: did the tap arrive, and who took it?
            let now = String(format: "%.3f", Date().timeIntervalSince1970)
            let taps = "The app's last taps (now \(now)):\n" + (Shared.read("taps.log") ?? "none")
            let app = XCUIApplication()
            let screen = app.state == .runningForeground
                ? "Hidden elements are listed too; the .png shows what is visible.\n" + app.debugDescription
                : "The app was not in front: it crashed or was closed. See the .png."
            let text = ["\(testCase.name)\n\(issue.compactDescription)", taps, screen].joined(separator: "\n\n")
            try? text.write(to: base.appendingPathExtension("txt"), atomically: true, encoding: .utf8)
            try? XCUIScreen.main.screenshot().pngRepresentation.write(to: base.appendingPathExtension("png"))
        }
        print("ios-slim: evidence \(base.path).txt")
    }
}
