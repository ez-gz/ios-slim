# Lessons: what didn't work, and how to make a suite faster

For whoever is about to try something faster, in ios-slim or in a test suite of their own, and for coding agents that do it. [What didn't
work](#what-didnt-work), [signals that mislead](#signals-that-mislead), [traps in the tools](#traps-in-the-tools), and [the
method](#how-to-make-a-suite-faster). What did work is in [How ios-slim works](how-it-works.md#every-technique).

Most of this happened as one private app's suite, 250 to 300 tests on one shared M1 Max, went from 25:33 to 6:31. Read small counts as
"this happened", not as rates.

**Five to know first**

1. Never tap again because a tap seems lost. Only the app knows.
2. A service that is off isn't free if something keeps asking for it.
3. The last line of an `xcodebuild` log can say "0 failures" after a crash.
4. Never edit a shell script that is running.
5. A clock on a shared Mac measures the neighbors.

## What didn't work

| Idea | What happened | Instead |
|---|---|---|
| **Taps** | | |
| Tap once nothing on the screen moves | A spinner in one corner held up taps in another: 348 of 1,554 taps of the private app's 353 UI tests waited the full 0.3 s | [Ask about the place of the tap](how-it-works.md#tap-when-the-button-is-still): 74 of 1,501, and 96 s of settling in place of 185 |
| Watch for movement only once the button's place is known | Finding it takes tens of ms. A button that jumped up to 65 ms after `tap()` began was missed in 28 of 84 taps. In the private app 7 of ~1,570 taps found their button had moved by then | The app notes where everything is before XCTest looks, and compares: 0 of 84 |
| Settle whenever XCTest asks for a place during a tap | It first asks for the place of an alert, to see whether that is in the way. Looking the button up again just then made it forget that the button is in this alert, and it pressed Cancel | Settle only for the button's own place |
| Tap again if the button had been covered | A test that wanted one tap got two, and failed | [Wait until it is clear](how-it-works.md#waiting-for-a-covered-button), then tap once |
| Don't send a tap at something covered | XCTest waited for its event and failed the test after 5 s | Delay an event, never swallow one |
| Look at the button alone until it is clear | One element's snapshot knows nothing of what is over it | Look at the whole screen |
| Hold the finger for 10 ms instead of 50 | 3% faster. A link inside a text lost 2 taps of 2; at 50 ms, 0 of 20 | Skip the pause *after* the press |
| A fixed pause of 0.1 s before taps, not 0.3 | Taps lost behind a closing sheet | Ask the app whether the sheet is gone |
| Read the button's `frame` before each tap | Suite 27% slower: each read looks at the whole screen | The app compares its own layers |
| Ask for stillness before *every* tap, not only after a wait | 309 and 301 s, against 280 and 275 s without, in turns. No tap was lost either way | Ask after a wait |
| Treat a tap that no gesture took as lost | 24 such taps in every run, and all had worked: text fields, rows, swipe buttons | Name only the cases where surely nothing ran |
| Write down the types of the views and gestures while the finger is down | SwiftUI's long names held the app up for 70 to 81 ms after a launch. A switch changes only if a timer of 10 ms ends before the finger lifts: 5 of 8 taps on one did nothing | Keep the types, spell them out after the lift: 0 of 8 lost, no time under the finger |
| Make touches inside the app | Not built: at most 22 ms a tap to gain, and no longer what a finger does | |
| **Swipes** | | |
| Stop a coasting list by setting its position | The next drag was taken for more scrolling | Leave it one point and a very low speed; UIKit ends it |
| Close a page with XCTest's fast drag | 0 of 12: iOS judges a drag by its first movement | Start with 16 points and a rest: 12 of 12 |
| **Looks and waits** | | |
| Reuse a look if nothing was laid out since | 4 of 346 answers were wrong, to save 4 to 7% at most | Use that signal only for *when* to look |
| Keep the tree of elements for the length of one look | Reading the whole tree got 10 to 12% faster, a run ~1% | Not worth it |
| Ask for accessibility attributes in groups | Right in all of 12,600 comparisons, and ~1 s saved in 25 | Not worth one more private method |
| Wait until the app has no timer left before checking that something does *not* appear | Analytics every 30 s and an Undo that stays for a while: up to 14 s a check | Ignore timers of 30 s and more, and let a check say how far ahead it looks |
| Launch again if the app hasn't started over in 8 s | A busy app did its setup twice, ~14 s each, three times in a run | The app says at once that it heard, and then gets longer |
| One time limit for the whole run | At 900 s it cut off healthy tests as the suite grew | 20 to 30 s of silence means stuck |
| Leave Xcode's debug checkers out of the test runner | It started in 2.8, 2.6, 3.4 s without them, 2.8, 2.5, 3.6 s with | |
| Turn off the input service's work for each tap | A few percent of one core | |
| **Builds** | | |
| Speed up `SwiftEmitModule`, 8.2 of the 17 s after changing one line of the private app | In the iOS 27 SDK `@State` is a macro, and all 550 are expanded again. With other flags 0.45 s, but Xcode can't set them for that step alone | Not solved |
| **Simulators** | | |
| Turn off `sleepd` | The home screen asked for it 1,000 times a second: a core, and another for the log lines | Leave it on |
| Turn off `gamed` | Xcode asks for it at each launch, and waited 10 s | Leave it on |
| Turn off `companionappd`, `companionmessagesd`, `eventkitsyncd`, `nanoappregistryd`, `nanomapscd`, `NPKCompanionAgent` | iOS turns them on at every boot, so each run paid for a restart | Leave them on |
| Services off from the very first boot | 7 of 15 launches hung for 20 s or more. iOS sets itself up then, and each of thousands of log lines waited for the missing log service | Boot once with everything on, then slim: 0 of 20 |
| `simctl boot --disabledJob` | Does nothing | [Write the file](how-it-works.md#services-off-before-the-boot) that `launchd` reads |
| Ask `launchd` what is *disabled* | The log service was, and ran on 3 of 4 simulators, in another domain | Ask what is *running* |
| Restart the simulator for services that came back | ~30 s in every run | Stop them |
| Clone a simulator during a run | macOS indexed the copy, the load average reached 274, and the guard stopped the run before its first test | Make simulators ahead of time, one at a time |
| Boot all simulators at once | The CPU was full, and the first of six was ready after 37 s, not 3. The whole run gained nothing | [Two at a time](evidence.md#opening-several-simulators) |
| Nine more services off, such as weather, CarPlay and Safari's bookmarks | 75 s of CPU time in a boot's first 30 s, not 80, one boot each | Too little for the risk |
| Close Spotlight in the simulator | 121 MB, and CPU ran out before memory did | |
| Write our own simulator | Not built: a pass has to mean what it means in Xcode | [simless](https://github.com/abacusai/simless) does it, and is open about the differences |
| **Sharing the work** | | |
| Divide the classes by last time's durations | One simulator idle for up to a minute. One test's 18 s was saved as its whole class's 95 | [One list](how-it-works.md#one-list-of-classes); remember only whole classes |
| Ask one particular simulator to hand over | It was in the middle of a long class: over a minute | Whichever is through first. Ask once: a repeated request sends a second one home |
| Ask for simulators while a class is left on the list | A misspelled class never leaves it: 49 simulators asked for in 13 minutes | Stop when a simulator could run nothing |
| Keep test databases between runs | Never vacuumed, so every search took 220 to 310 ms | `VACUUM (ANALYZE)` once after filling, 2.6 s: 10 to 30 ms. `ANALYZE` alone didn't help |
| Don't let test databases wait for the disk (`synchronous_commit = off`) | A commit took 0.1 ms in place of 3.8, and 80 UI test runs in pairs were no faster | Leave it on |
| Load the Mac to see how it copes | Four compiles beside a run froze everybody's databases for two minutes | Repeat the test. At low priority (`taskpolicy -c utility`) four compiles delayed nothing by more than 16 ms |

**A new simulator is slow without ios-slim too.** One that was never slimmed hung in 3 of 4 launches in its first five minutes. If the first test on a
new simulator times out, on a build server for instance, boot it once, shut it down, and boot it again before the tests.

**Tests that had never been independent.** With one simulator, classes ran in the same order on the same data. With two, four classes failed at once,
each on something an earlier class had left. One had passed for weeks on another test's row. Plan for this when you go from one simulator to several.

## Signals that mislead

- **"Executed 0 tests, with 0 failures".** XCTest prints it after a crash, about what came after. "Restarting after unexpected exit" also comes after
  an ordinary failure. Read each test's own line, and count what should have run. We once believed a wrapper's exit code: "clean", for a run with 2
  failures and about 20 tests that never ran.
- **`Critical process X crashed in (null)`.** The crash can have been on another simulator. Xcode tells every test runner by the name of the process,
  so one crash failed the test that was running on every simulator with that app: 284 such failures in 18 runs. The crash report names the simulator,
  but it is there 1 to 9 s after the crash and the test fails within two. From the 25th report of an app on, macOS wrote hardly any. A first fix that
  read the reports ignored none of 15 crashes. A second looked up where new processes run, and still let 1 or 2 of 13 tests fail: on a very busy Mac
  an app was iOS's launcher, `xpcproxy_sim`, for up to 36 s, and we had stopped looking after ten. A third had the app note its own id, and ignored an
  app that died before it could. What a process has from its first moment is its parent, the `launchd_sim` of its simulator. And three
  crashes had blamed nobody: it takes one while a test launches its app, or many.
- **The load average.** It read 54 with half the CPU idle, and over 100 on a Mac that was fine: a simulator has hundreds of threads that are ready for
  a moment. Use idle CPU, free memory, and how fast the screen answers.
- **Time on a shared Mac.** We took away about 30 s of tests, and the run went from 605 to 638 s: somebody was compiling. Another afternoon the same
  tests took up to 26% longer. To compare two runs, take the tests that the change doesn't touch: the median of their ratios says how much slower the
  Mac was.
- **Memory of a fresh simulator.** One prepared in another way seemed to save 475 MB after 30 s. A minute later most of that was gone. Compare at the
  same age, three minutes or more, on the same macOS: one version had a bug worth 2 GB a simulator.
- **A test that can't fail.** A test of the sort order passed with the list upside down, because the rows had nothing to compare. Break the app to see
  the test notice.
- **"The Mac hung because it was busy."** Four hangs were [a deadlock in macOS](how-it-works.md#what-keeps-the-mac-alive), with the CPU mostly idle.
  Overload looks different: things get slow, and recover.

## Traps in the tools

- **Bash reads a script as it runs, by position in the file.** One edit during a full run, and simulators that joined later read from the wrong place:
  2 tests failed and about 20 silently never ran. Wrap the script in `{ …; exit; }`, or replace the file. Don't update ios-slim during a run either.
- **`while ! grep -q … log; do sleep 0.1; done`** looks harmless. Ours came to 120 processes a second, and the Mac seemed too busy for another
  simulator. Wait in the kernel (`kqueue`), or ask it directly.
- **`kill -9` can't be caught,** so cleanup in a parent isn't enough. Two `xcodebuild` processes went on testing without their run, and booted a
  simulator that had been shut down. A small process between the two has to notice (`ios_slim/child.py`).
- **`objc_getClass` inside a callback of `objc_addLoadImageFunc` deadlocks:** the runtime holds its own lock. Ask on the main queue's next turn.
- **An open search field counts as a presented screen, and `dismiss` leaves it.** Waiting for it to go cost 8 s and a launch.
- **`simctl` can't answer a permission alert.** Make the app [not ask under test](fast-tests.md#start-in-the-state-the-test-is-about).
- **A macOS update** removed every list of services that are off, needed a minute to mount the iOS runtime, and left one simulator stuck in "Shutting
  Down" until its `launchd_sim` was ended.

## How to make a suite faster

Each step has the mistake or the find that taught it.

**1. Protect the machine first.** Build a small watcher that reads the Mac, ends a run in trouble, and keeps the readings of the minutes before. Ours
ended the first try at two simulators before a single test ran. Without that log we would still blame load for a macOS bug.

**2. Measure where the time goes, and make the table add up.** The machine is full, or it is idle while tests wait, or work stands in line. We had all
three, one after the other.

- *Waiting:* 217 waits of a second or more were a third of the test time, and a run added about 2 W to the CPU's power.
- *In line:* 205 of 326 runs began within 15 s of the one before ending, and builds held simulators they didn't use.
- *Full:* only with four simulators was the CPU the limit, at 91 to 98% busy. Of what the app under test used, its own code was 4.7%. Making the app
  faster would have gained nearly nothing.

`ios-slim test --costs`, `bench/where.py` on a run's folder, `sample <process> 10`, and a count of the processes started each second find most of it.

**3. Choose a number that survives noise.** Best first: counts (launches, looks, waits), CPU seconds of the app, seconds in tests over the same tests,
and wall time only on a Mac you have to yourself. Keep steps in which the suite grew in your table, or the next change looks better or worse than it
is.

**4. Change one thing, and run both ways in turns.** Before, after, before, after: a Mac that gets busier looks like a change. Four runs a side is the
least that can show a difference; with three, luck alone separates them 1 time in 10. [Two scripts](evidence.md#measure-it-on-your-own-project) do the
runs and the test. With two changes, run all four combinations. If you can't separate them, say so wherever you quote the number.

**5. Give every change an off switch, and keep it.** It makes the comparison possible without a build. Later it answers "is it this?" in one run.

**6. Audit every clever signal against the slow truth.** Most of the speed came from replacing "wait and see" with "the app says so", and a wrong
signal makes a wrong test. [Those that ios-slim uses passed](evidence.md#checks-that-count). "Nothing changed, reuse the last look" had looked as
safe, and was wrong 4 times in 346. Keep the audit as a command, since each new Xcode needs it, or let the tool run it.

**7. See that the tests still catch bugs.** Nothing goes red when a faster suite notices less. After folding nine tests into others we put eleven bugs
into the app: the old and new tests both caught nine, only the new ones caught a tenth, and neither caught the last. Compare which controls the tests
touch, before and after.

**8. Repeat before you believe, and state the odds.** One green run missed three problems that repeating found. "Failed 1 time in 8, now 40 of 40" can
be judged; "fixed" can't. `ios-slim test X --repeat 20` does it. A cause you haven't proven is a guess; write it down as one.

**9. Suspect your last improvement.** Keeping databases saved 33 to 40 s a run and made every search slow. Remembering durations gave a better order
until one test's time was saved as its class's. After each change, look for the time it moved elsewhere.

**10. Keep the dead ends, with the number.** Somebody has the same idea in a month, and it may be you. A dead end can come back: ending swipes at once
was taken out because a drag stopped working. The drag had its own fault. With that fixed, the change took a suite from 585 to 532 s.

**Stop** when the largest row in your table is the app doing real work, or a test you can delete.

### Which tests for a change?

- **"All tests that run the changed code" is nearly all of them.** In the private app most tests pass through the home screen, so for a usual change
  it was 85 to 100% of the suite. Which test runs which function costs almost nothing to know: build with coverage and read the counters
  after each test (787 s of tests with, 782 without).
- **Take the tests that go deepest into the changed file, not the quickest.** 50 conditions were turned round, one at a time, in functions that
  many tests run. The whole suite noticed 31. Of those, the 5 deepest tests caught 27, the 5 quickest 20, and 5 at random about 20. "Deepest" is
  the sum, over the file's functions that a test runs, of log(all tests / tests that run it).
- **So a picked handful is for while you work.** It misses faults that the suite finds: run everything before you merge. ios-slim doesn't pick tests
  for you.

### Several agents, one Mac

- **One queue for everybody.** Advice doesn't lock a simulator. Two agents that follow the same good advice still collide.
- **Let a killed run clean up by dying.** Agents are stopped at any moment. End callers at random, shut a simulator down in the middle of a run, and
  see that nothing is stuck.
- **Change a shared tool beside the old one,** off by default, until it has passed a full run. Expect both versions at once: branches that hadn't
  merged still took the old lock, so the new queue noticed that lock.
- **Judge a run by its seconds in tests, against the median of the last five.** The wall time says who else was there.

### Reviews by other models

An agent that wrote the code believes in it. ios-slim was read by other models several times over.

- **Ask for one thing:** "find a run that says passed and shouldn't". One round found six ways, and the next found four more.
- **Turn each finding into a test that fails first.** A stand-in for `xcodebuild` plays crashes, stalls and killed runs without a simulator.
- **Check a finding before you act on it.** One review reported a file missing that was there.
- **Give reviewers different readers to be:** a stranger with a clean Mac, a skeptic, somebody who only wants to delete. What two of them find comes
  first. Our own simulators, in use for months, never showed that new ones hang. The first one that ios-slim made itself did.
