# The injected libraries

The app under test and the test runner each load a library built from this folder. [How it works](../docs/how-it-works.md) says what each
part does and what it gains. The comment at the top of a file says why it is needed and what turns it off.

## Add a part

1. **Choose the side.** What only the app knows goes in `app/`, what changes XCTest in `runner/`. Both libraries get `Shared.swift`.
   `build.sh` finds a new Swift file by itself; a C or Objective-C file has to be named there.
2. **Give it an off switch.** Its `Start.swift` starts it if `Shared.has("name")`, and `PARTS` in `ios_slim/xctestrun.py` says which
   `--without` turns that name off. Use an existing one if you can. If one side waits for a signal from the other, both go off together. In
   the runner, start it before `Costs.install()`, which times what it finds. What is in `speed/` runs before Swift does, and reads the
   switch itself. A new way to wait goes into `Waits.install()`, and sets `Waits.lastSeen` when it saw what it waited for: the next tap then
   lets the spot under the finger settle first. `Taps.swift` gets the point from XCTest after any scroll. Without it, the app
   checks the whole screen, as it does for `isHittable`.
3. **Check before you replace.** `Shared.method`, or `slim_method` in C, returns a method only if its types are the ones you saw. They say
   nothing about a stored value or about a block's arguments, so check those too, as `Touches.swift` and `Taps.swift` do. If something
   doesn't fit, leave out whatever depends on it. A method that doesn't fit is reported already; call `unfit` only for your own checks.
4. **Call what you replaced,** unless skipping it is the point. It may be an analytics SDK's own replacement. Hold no lock while you call:
   it can come back to you, or be waiting for another thread that has.
5. **Take no time under the finger.** A touch lasts 50 ms. Work on the app's main thread in that time can make UIKit miss it, as
   `Lost.swift` once did. Take notes, and do the rest after the lift.
6. **Expect no answer.** Every wait for a signal needs a limit, after which the test does what XCTest would have done.
7. **Audit it.** Matching types don't prove that a method still means the same. Compare the fast answer with the slow one, as
   `ChangeWatch.swift` and `speed/check.swift` do, and run the same tests [with the part and without it](../AGENTS.md#testing).
8. **Write it down:** a row in [Every technique](../docs/how-it-works.md#every-technique), the measurement in
   [Evidence](../docs/evidence.md), and what didn't work in [Lessons](../docs/lessons.md).
