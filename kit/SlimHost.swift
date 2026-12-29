import XCTest

/// Copy this file into your UI test target if tests need something done on the Mac: rows put in a database, a push sent.
///
///     try slimHost("add-book", "Dune")
///
/// runs the `request` command of `.ios-slim.json` on the Mac with those words as its arguments, waits for it, and returns what
/// it printed. It is asked through a file and noticed in 50 ms; starting a shell script per test cost more than the script.
@discardableResult
func slimHost(_ words: String..., timeout: TimeInterval = 15) throws -> String {
    struct Failed: Error, CustomStringConvertible { let description: String }
    guard let udid = ProcessInfo.processInfo.environment["SIMULATOR_UDID"] else { throw Failed(description: "not in a simulator") }
    let folder = "/tmp/ios-slim-\(getuid())/\(udid)", nonce = UUID().uuidString
    try? FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    try? FileManager.default.removeItem(atPath: folder + "/host.ack")
    try ([nonce] + words).joined(separator: "\n").write(toFile: folder + "/host.request", atomically: true, encoding: .utf8)
    let start = Date()
    while Date().timeIntervalSince(start) < timeout {
        if let text = try? String(contentsOfFile: folder + "/host.ack", encoding: .utf8) {
            let parts = text.split(separator: "\n", maxSplits: 2, omittingEmptySubsequences: false).map(String.init)
            if parts.first == nonce {
                let said = parts.count > 2 ? parts[2] : ""
                guard parts.count > 1, parts[1] == "ok" else { throw Failed(description: "`\(words.joined(separator: " "))` failed on the Mac: \(said)") }
                return said
            }
        }
        RunLoop.current.run(until: Date().addingTimeInterval(0.02))
    }
    throw Failed(description: "the Mac didn't answer `\(words.joined(separator: " "))` in \(Int(timeout)) s. Is `request` set in .ios-slim.json?")
}
