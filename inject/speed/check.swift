// Compares conformances.c with the Swift runtime, counts what quiet.m silenced and sees that looks.m finds XCTest's logging.
// check.sh builds and runs it in a simulator. Exit code 1: a wrong answer, or a table nobody asks. 3: too little was compared.
import Foundation
import MachO
import MapKit
import StoreKit
import SwiftUI

guard CommandLine.arguments.count > 1 else { exit(0) }   // check.sh wants to know whether anything runs here at all

let all = UnsafeMutableRawPointer(bitPattern: -2)
typealias Ask = @convention(c) (UnsafeRawPointer, UnsafeRawPointer) -> UnsafeRawPointer?
let runtime = unsafeBitCast(dlsym(all, "swift_conformsToProtocol")!, to: Ask.self)
struct Answer { var kind: Int, conformance: UnsafeRawPointer? }
// Swift hands two words back in the registers C does.
typealias Table = @convention(thin) (UnsafeRawPointer, UnsafeRawPointer) -> Answer
let table = unsafeBitCast(dlsym(all, "slim_conformance")!, to: Table.self)
/// How many the table holds, 0 if it gave up. `false`: until the next call the runtime answers by itself.
let use = unsafeBitCast(dlsym(all, "slim_conformances")!, to: (@convention(c) (Bool) -> UInt32).self)
/// What the table says: a conformance, none (`certainlyNot`), or that it doesn't know.
func ours(_ type: UnsafeRawPointer, _ proto: UnsafeRawPointer) -> Answer { table(proto, (type + 8).load(as: UnsafeRawPointer.self)) }
let thisOne = 0, certainlyNot = 3

// Some of these a real app loads only when a keyboard comes up.
for name in ["AssistantServices", "TextInput"] { dlopen("/System/Library/PrivateFrameworks/\(name).framework/\(name)", RTLD_NOW) }
dlopen("/System/Library/Frameworks/CoreML.framework/CoreML", RTLD_NOW)
typealias Count = @convention(c) () -> Int32
let silenced = unsafeBitCast(dlsym(all, "slim_silenced")!, to: Count.self)()
print("\(abs(silenced)) of iOS's statistics silenced\(silenced > 0 ? "" : ", NOT ALL")")

// Its other half waits for a look at a real screen; if iOS has changed there, looks only take longer.
dlopen(CommandLine.arguments[1] + "/Library/PrivateFrameworks/XCTAutomationSupport.framework/XCTAutomationSupport", RTLD_NOW)
unsafeBitCast(dlsym(all, "slim_quicken_looks")!, to: (@convention(c) () -> Void).self)()
let quick = unsafeBitCast(dlsym(all, "slim_looks")!, to: Count.self)() == 1
let text = withVaList([7]) { NSString(format: "%d of 7", arguments: $0) }
print("XCTest's debug lines \(quick ? "" : "NOT ")found, any other text is \"\(text)\"")
guard text == "7 of 7" else { exit(1) }

func relative(_ p: UnsafeRawPointer) -> UnsafeRawPointer { p + Int(p.load(as: Int32.self)) }
/// A relative pointer whose last bit says that it leads to a pointer.
func maybeIndirect(_ p: UnsafeRawPointer) -> UnsafeRawPointer {
    let offset = p.load(as: Int32.self), to = p + Int(offset & ~1)
    return offset & 1 == 1 ? to.load(as: UnsafeRawPointer.self) : to
}
/// How a conformance names its type: 0 by its descriptor, 1 by a pointer to that, 2 and 3 an Objective-C class.
func kind(of conformance: UnsafeRawPointer) -> UInt32 { (conformance + 12).load(as: UInt32.self) >> 3 & 7 }
func section(_ name: String) -> [UnsafeRawPointer] {
    (0..<_dyld_image_count()).flatMap { i -> [UnsafeRawPointer] in
        var size: UInt = 0
        guard let h = _dyld_get_image_header(i) else { return [] }
        let header = UnsafeRawPointer(h).assumingMemoryBound(to: mach_header_64.self)
        guard let at = getsectiondata(header, "__TEXT", name, &size) else { return [] }
        return (0..<Int(size) / 4).map { UnsafeRawPointer(at) + $0 * 4 }
    }
}
/// The metadata of a struct or enum (or `kinds`) that isn't generic and is ready as it is (one that has to be put together
/// first may need a library that isn't there).
func type(_ d: UnsafeRawPointer, _ kinds: [UInt32] = [17, 18]) -> UnsafeRawPointer? {
    let flags = d.load(as: UInt32.self), isGeneric = flags & 0x80 != 0, isReady = flags >> 16 & 3 == 0
    guard kinds.contains(flags & 0x1f), !isGeneric, isReady, (d + 12).load(as: Int32.self) != 0 else { return nil }
    typealias Accessor = @convention(thin) (Int) -> UnsafeRawPointer
    return unsafeBitCast(relative(d + 12), to: Accessor.self)(0)
}

var wrong = 0, yes = 0, protocols: [UnsafeRawPointer: Int] = [:]
let reach = unsafeBitCast(dlsym(all, "slim_reach")!, to: Count.self)()
let reached = ["nothing", "iOS's types, NOT the app's", "every type"][Int(reach)]
print("\(use(true)) conformances in the table; the runtime asks it about \(reached)")
guard use(true) > 0, reach > 0 else { exit(1) }
// Every conformance there is: the table has it.
for record in section("__swift5_proto") {
    let c = maybeIndirect(record), p = maybeIndirect(c)
    protocols[p, default: 0] += 1
    guard kind(of: c) <= 1 else { continue }
    var d = relative(c + 4)
    if kind(of: c) == 1 { guard let to = d.load(as: UnsafeRawPointer?.self) else { continue }; d = to }
    guard let t = type(d) else { continue }
    yes += 1
    let answer = ours(t, p)
    if answer.kind == certainlyNot || (answer.kind == thisOne && answer.conformance != c) { wrong += 1 }
}
print("\(yes) conformances of structs and enums, \(wrong) denied or mistaken for another")

// The app's own types, with the table on: conformances that hold, that hold for some, that are inherited, and (the last two
// that hold) of an Objective-C class and a C struct, which the table leaves to the runtime.
protocol Mark {}
struct Marked: Mark {}; struct Bare {}; class Parent: Mark {}; final class Child: Parent {}; class Alone {}; class Old: NSObject {}
struct Box<T> { var inside: T }
extension Box: Mark where T: Mark {}
extension Optional: Mark where Wrapped: Mark {}
extension Old: Mark {}
extension NSArray: Mark {}
extension CGRect: Mark {}
@inline(never) func has<P>(_ value: Any, _: P.Type) -> Bool { value is P }
let own: [(Any, Bool)] = [
    (Marked(), true), (Bare(), false), (Parent(), true), (Child(), true), (Alone(), false), (Old(), true), (NSObject(), false),
    (Box(inside: Marked()), true), (Box(inside: Bare()), false), (Box(inside: Box(inside: Child())), true),
    (Box(inside: Box(inside: 1)), false), (Box(inside: Marked?.none), true), (Box(inside: Bare?.none), false),
    (Box(inside: [Marked()]), false), ((1, 2), false), (NSArray(), true), (NSDate(), false), (CGRect.zero, true), (CGPoint.zero, false)]
for (value, marked) in own where has(value, (any Mark).self) != marked { print("WRONG about \(Swift.type(of: value))"); wrong += 1 }

// Any type with any protocol: the runtime by itself finds the same conformance, or none either. A witness table begins with
// the conformance it is for.
var random = SystemRandomNumberGenerator(), same = [0, 0], runtimeTime = 0.0, ourTime = 0.0
let types = section("__swift5_types").compactMap { type(maybeIndirect($0)) }
let common = protocols.sorted { $0.value > $1.value }.prefix(60).map(\.key)
func now() -> UInt64 { DispatchTime.now().uptimeNanoseconds }
func compare(_ t: UnsafeRawPointer, _ p: UnsafeRawPointer) {
    _ = use(true)
    var from = now()
    let answer = ours(t, p), tableTook = Double(now() - from)
    guard answer.kind == certainlyNot || answer.kind == thisOne else { return }
    _ = use(false)
    from = now()
    let witnesses = runtime(t, p)
    if answer.kind == certainlyNot { ourTime += tableTook; runtimeTime += Double(now() - from) }
    if witnesses?.load(as: UnsafeRawPointer?.self) != answer.conformance { wrong += 1 }
    same[answer.kind == thisOne ? 1 : 0] += 1
}
func forAWhile(_ body: () -> Void) { let end = Date().addingTimeInterval(9); while Date() < end { body() } }
forAWhile { compare(types.randomElement(using: &random)!, common.randomElement(using: &random)!) }
let held = section("__swift5_proto").map(maybeIndirect).filter { kind(of: $0) == 0 }
forAWhile { let c = held.randomElement(using: &random)!; if let t = type(relative(c + 4)) { compare(t, maybeIndirect(c)) } }

// What only the front door answers: that a class, a tuple or a function doesn't conform.
let surelyNot = unsafeBitCast(dlsym(all, "slim_surely_not")!, to: (@convention(c) (UnsafeRawPointer, UnsafeRawPointer) -> Bool).self)
let classes = section("__swift5_types").compactMap { type(maybeIndirect($0), [16]) }, everyProtocol = Array(protocols.keys)
var noes = [0, 0]
func deny(_ t: UnsafeRawPointer, _ p: UnsafeRawPointer, _ kind: Int) {
    _ = use(true)
    guard surelyNot(t, p) else { return }
    _ = use(false)
    noes[kind] += 1
    if runtime(t, p) != nil { wrong += 1 }
}
forAWhile { for p in [common, everyProtocol] { deny(classes.randomElement(using: &random)!, p.randomElement(using: &random)!, 0) } }
let plain: [Any.Type] = [(Int, String).self, (() -> Void).self, (@MainActor @Sendable (Int) async throws -> String).self]
for t in plain { for p in everyProtocol { deny(unsafeBitCast(t, to: UnsafeRawPointer.self), p, 1) } }
print("\(classes.count) classes: \(noes[0]) pairs denied;",
      "\(plain.count) tuples and functions with \(everyProtocol.count) protocols: \(noes[1]) denied")
let count = Double(max(same[0], 1))
print("\(types.count) types; \(same[0]) random pairs that don't conform and \(same[1]) that do; \(wrong) wrong in all;",
      String(format: "for a no the runtime took %.0f us, the table %.2f us", runtimeTime / count / 1e3, ourTime / count / 1e3))
guard wrong == 0, use(true) > 0 else { exit(1) }
let comparedEnough = yes > 1000 && same.min()! > 1000 && noes.min()! > 1000
// A runtime as quick as the table would mean that the table was compared with itself.
exit(comparedEnough && runtimeTime / count > 10_000 ? 0 : 3)
