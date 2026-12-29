# Lessons

What didn't work, which signals lied, and how to make a test suite faster with coding agents. For anyone about to do that, with
ios-slim or without it. What did work is in [how it works](how-it-works.md).

All of it happened while one private app's suite, 250 to 300 tests on one shared M1 Max, went from 25:33 to 6:31. Most counts are
small: read them as "this happened", not as rates. [evidence.md](evidence.md) says how things were measured.

**Five to know first**

1. Never tap again because a tap seems lost. Only the app knows.
2. A service that is off isn't free if something keeps asking for it.
3. The last line of an `xcodebuild` log can say "0 failures" after a crash.
4. Never edit a shell script that is running.
5. A clock on a shared Mac measures the neighbors.

## What didn't work

| Idea | What happened | Instead |
|---|---|---|
| **Tests** | | |
| Tap again if the button had been covered | A test that wanted one tap got two, and failed | [Wait until it is clear](how-it-works.md#waiting-for-a-covered-button), then tap once. Repeat only if the app says that nothing ran |
| Don't send a tap at something covered | XCTest waited for its event and failed the test after 5 s | Delay an event, never swallow one |
| Wait by looking at the button alone until it is clear | One element's snapshot knows nothing of what is over it | Look at the whole screen |
| Hold the finger for 10 ms instead of 50 | 3% faster. A link inside a text lost 2 taps of 2; at 50 ms, 0 of 20 | Skip the pause *after* the press |
| A fixed pause of 0.1 s before taps, not 0.3 | Taps lost behind a closing sheet | Ask the app whether anything moves |
| Read the button's `frame` before each tap | Suite 27% slower: each read looks at the whole screen, ~0.3 s then | The app compares its own layers |
| Ask for stillness before *every* tap, not only after a wait | 280 and 275 s without, 309 and 301 s with, in turns. No tap was lost either way | Keep a record of the last taps. It showed what a lost tap is |
| Treat a tap that no gesture took as lost | 24 such taps in every run, and all had worked: text fields, rows, swipe buttons | Name only the cases where surely nothing ran |
| Stop a coasting list by setting its position | The next drag was taken for more scrolling | Leave it one point and a very low speed; UIKit ends it |
| Close a page with XCTest's fast drag | 0 of 12: iOS judges a drag by its first movement | Start with 16 points and a rest: 12 of 12 |
| Launch again if the app hasn't started over in 8 s | A busy app did its setup twice, ~14 s each, three times in a run | The app says at once that it heard, and then gets 17 s |
| One time limit for the whole run | At 900 s it cut off healthy tests as the suite grew | 20 to 30 s of silence means stuck |
| Reuse a look at the screen if nothing was laid out since | 4 of 346 answers were wrong, to save 4 to 7% at most | Use that signal only for *when* to look: a miss costs 0.3 s, not a wrong answer |
| Ask for accessibility attributes in groups | Right in all of 12,600 comparisons, and ~1 s saved in 25 | Not worth one more private method |
| Make touches inside the app | Not built: at most 22 ms a tap to gain, and no longer what a finger does | |
| Leave Xcode's debug checkers out of the test runner | Its start took 2.8, 2.6 and 3.4 s without them, 2.8, 2.5 and 3.6 s with | |
| Wait until the app has no timer left, before checking that something does *not* appear | Analytics sent every 30 s and an Undo that stays for a while kept the app "busy": up to 14 s a check | Ignore timers of 30 s and more, and let a check say how far ahead it looks |
| Turn off the input service's work for each tap | A few percent of one core | |
| Write our own simulator | Not built: a pass has to mean what it means in Xcode | [simless](https://github.com/abacusai/simless) does it, and is open about the differences |
| **Simulators** | | |
| Turn off `sleepd` | The home screen asked for it 1,000 times a second: a core, and another for the log lines | Leave it on |
| Turn off `gamed` | Xcode asks for it at each launch, and waited 10 s | Leave it on |
| Turn off `companionappd`, `companionmessagesd`, `eventkitsyncd`, `nanoappregistryd`, `nanomapscd`, `NPKCompanionAgent` | iOS turns them on at every boot, so each run paid for a restart | Leave them on |
| Services off from the very first boot | 7 of 15 launches hung for 20 s or more. iOS sets itself up then, with thousands of log lines a second, and each waited for the missing log service | Boot once with everything on, shut down, boot slim: 0 of 20 |
| `simctl boot --disabledJob` | Does nothing | [Write the file](how-it-works.md#services-off-before-the-boot) that `launchd` reads |
| Ask `launchd` what is *disabled* | The log service was, and ran on 3 of 4 simulators, in another domain | Ask what is *running* |
| Restart the simulator for services that came back | ~30 s in every run | Stop them |
| Clone a simulator during a run | macOS began to index the copy; the load average reached 274, and the guard stopped the run before its first test | Make simulators ahead of time, one at a time |
| Close Spotlight in the simulator | 121 MB, and CPU ran out before memory did | |
| **Sharing the work** | | |
| Divide the classes by last time's durations | One simulator idle for up to a minute. One test's 18 s was saved as its whole class's 95 | [One list](how-it-works.md#one-list-of-classes); remember only whole classes |
| Ask one particular simulator to hand over | It was in the middle of a long class: over a minute | Whichever is through first. Ask once: a repeated request sends a second one home |
| Ask for simulators while a class is left on the list | A misspelled class never leaves it: 49 simulators asked for in 13 minutes | Stop when a simulator could run nothing |
| Keep test databases between runs | They had never been vacuumed, so every search took 220 to 310 ms, for ever | `VACUUM (ANALYZE)` once after filling, 2.6 s: 10 to 30 ms. `ANALYZE` alone didn't help |
| Load the Mac to see how it copes | Four compiles beside a test run froze everybody's databases for two minutes | To reproduce a flaky test, repeat the test. At low priority (`taskpolicy -c utility`) four compiles delayed nothing by more than 16 ms |

**A new simulator is slow without ios-slim too.** One that was never slimmed hung in 3 of 4 launches in its first five minutes. If
the first test on a new simulator times out, on a build server for instance, boot it once, shut it down, and boot it again before
the tests.

**Tests that had never been independent.** With one simulator, classes ran in the same order on the same data. With two, four
classes failed at once, each on something an earlier class had left. One had passed for weeks on another test's row. Plan for this
when you go from one simulator to several.

## Signals that mislead

- **"Executed 0 tests, with 0 failures".** XCTest prints it after a crash, about what came after. "Restarting after unexpected exit"
  also comes after an ordinary failure. Read each test's own line, and count what should have run. We once believed a wrapper's exit
  code: "clean", for a run with 2 failures and about 20 tests that never ran.
- **The load average.** It read 54 with half the CPU idle, and over 100 on a Mac that was fine: a simulator has hundreds of threads
  that are ready for a moment. Use idle CPU, free memory, and how fast the screen answers.
- **Wall time on a shared Mac.** We took away about 30 s of tests, and the run went from 605 to 638 s. Somebody was compiling.
- **Memory of a fresh simulator.** One prepared in another way seemed to save 475 MB after 30 s. A minute later most of that was
  gone. Compare at the same age, three minutes or more, on the same macOS: one version had a bug worth 2 GB a simulator.
- **A test that can't fail.** A test of the sort order passed with the list upside down, because the rows had nothing to compare. Assert a minimum
  count, and break the app to see the test notice.
- **"The Mac hung because it was busy."** Four hangs were [a deadlock in macOS](how-it-works.md#what-keeps-the-mac-alive), with the
  CPU mostly idle. Overload looks different: things get slow, and recover.

## Traps in the tools

- **Bash reads a script as it runs, by position in the file.** One edit during a full run, and simulators that joined later read
  from the wrong place: 2 tests failed and about 20 silently never ran. Wrap the script in `{ …; exit; }`, or replace the file.
  Don't update ios-slim during a run either.
- **`while ! grep -q … log; do sleep 0.1; done`** looks harmless. Ours came to 120 processes a second, and the Mac seemed too busy
  for another simulator: the watching took the room of what it watched. Wait in the kernel (`kqueue`), or ask it directly.
- **`kill -9` can't be caught,** so cleanup in a parent isn't enough. Two `xcodebuild` processes went on testing without their run,
  and booted a simulator that had been shut down. A small process between the two has to notice (`ios_slim/child.py`).
- **`objc_getClass` inside a callback of `objc_addLoadImageFunc` deadlocks:** the runtime holds its own lock. Ask on the main
  queue's next turn.
- **An open search field counts as a presented screen, and `dismiss` leaves it.** Waiting for it to go cost 8 s and a launch.
- **A permission alert outlives its app,** and covers whichever run comes next, 60 s a tap. `simctl` can't answer it. Make the app
  [not ask under test](fast-tests.md).
- **A macOS update** removed every list of services that are off, needed a minute to mount the iOS runtime, and left one simulator
  stuck in "Shutting Down" until its `launchd_sim` was ended.

## How to make a suite faster

This is the method, as advice. Each step has the mistake or the find that taught it.

**1. Protect the machine first.** Build the stop before the speed: a small watcher that reads memory, the screen's response and
frozen processes, ends the run, and keeps the readings of the minutes before. Ours ended the first try at two simulators before a
single test ran. Without that log we would still blame load for a macOS bug.

**2. Measure where the time goes, and make the table add up.** There are three different problems: the machine is full, it is idle
while tests wait, or work stands in line. We had all three, one after the other.

- *Waiting:* 217 waits of a second or more were a third of the test time, and a run added about 2 W to the CPU's power.
- *In line:* 205 of 326 runs began within 15 s of the one before ending, and builds held simulators they didn't use.
- *Full:* only with four simulators was the CPU the limit, at 91 to 98% busy. Of what the app under test used, its own code was
  4.7%. Making the app faster would have gained nearly nothing.

`ios-slim test --costs`, `bench/where.py` on a run's folder, `sample <process> 10`, and a count of the processes started each second
find most of it.

**3. Choose a number that survives noise.** Best first: counts (launches, looks, waits), CPU seconds of the app, seconds in tests
over the same tests, and wall time only on a Mac you have to yourself. Leave steps in which the suite grew in your own table, or the
next change looks better or worse than it is.

**4. Change one thing, and run both ways in turns.** Before, after, before, after: a Mac that gets busier looks like a change. Four
runs a side is the least that can show a difference; with three, luck alone separates them 1 time in 10. `bench/compare.py` says
whether it is more than noise, and `bench/run.sh` does the runs. With two changes, run all four combinations. If you can't separate
them, say so wherever you quote the number.

**5. Give every change an off switch, and keep it.** It makes the comparison possible without a build. Later it answers "is it
this?" in one run.

**6. Audit every clever signal against the slow truth.** Most of the speed came from replacing "wait and see" with "the app says
so", and a wrong signal makes a wrong test. Keep the audit as a command, since each new Xcode needs it, or let the tool run it.

| Signal | Compared with | Result |
|---|---|---|
| Something changed on the screen | A look every 0.1 s | 270 seen, 2 missed: a system pop-up. So there is also a look every 0.3 s |
| `exists` through the first match | The full query | 89 answers, all equal |
| "This type doesn't conform" | The Swift runtime | 102,073 random pairs, 0 wrong |
| "Nothing changed, reuse the last look" | A new look | 4 of 346 wrong. Dropped, though it had looked safe |

**7. See that the tests still catch bugs.** Nothing goes red when a faster suite notices less. After folding nine tests into others
we put eleven bugs into the app: the old and new tests both caught nine, only the new ones caught a tenth, and neither caught the
last. Compare which controls the tests touch, before and after. And count what should have run.

**8. Repeat before you believe, and state the odds.** One green run missed three problems that repeating found. "Failed 1 time in 8,
now 40 of 40" can be judged; "fixed" can't. `ios-slim test X --repeat 20` does it. A cause you haven't proven is a guess; write it
down as one.

**9. Suspect your last improvement.** Keeping databases saved 33 to 40 s a run and made every search slow. Remembering durations
gave a better order until one test's time was saved as its class's. After each change, look for the time it moved elsewhere.

**10. Keep the dead ends, with the number.** Somebody has the same idea in a month, and it may be you. A dead end can come back:
ending swipes at once was taken out because a drag stopped working. The drag had its own fault. With that fixed, the change took a
suite from 585 to 532 s.

### Several agents, one Mac

- **One queue for everybody.** Advice doesn't lock a simulator. Two agents that follow the same good advice still collide.
- **Let a killed run clean up by dying.** Agents are stopped at any moment. A run that *is* its process leaves nothing behind.
- **Change a shared tool beside the old one,** off by default, until it has passed a full run. Expect both versions at once:
  branches that hadn't merged still took the old lock, so the new queue noticed that lock.
- **Refuse nonsense early,** and kill it on purpose: end callers at random, shut a simulator down in the middle of a run, and see
  that nothing is stuck.
- **When everyone has to stop, agree on it.** Ask, wait until each session says it has stopped, do the work, and say that it is open
  again.
- **Judge a run by its seconds in tests, against the median of the last five.** The wall time says who else was there.

### Reviews by other models

An agent that wrote the code believes in it. ios-slim was read by other models and by one that played a first-time user, several
times over.

- **Ask for one thing:** "find a run that says passed and shouldn't". One round found six ways, and the next found
  four more.
- **Turn each finding into a test that fails first.** A stand-in for `xcodebuild` plays crashes, stalls and killed runs in half a
  minute, with no simulator. Each test was seen to fail with its piece of code broken.
- **Check a finding before you act on it.** One review reported a file missing that was there.
- **Give reviewers different readers to be:** an agent with a two-minute limit, a stranger with a clean Mac, a skeptic, somebody who
  only wants to delete. They find different things, and what two of them find comes first.
- **Try it as a stranger would.** Our own simulators, in use for months, never showed that new ones hang. The first one that ios-slim
  made itself did.

Stop when the largest row in your table is the app doing real work, or a test you can delete.
