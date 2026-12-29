#!/usr/bin/python3
"""bench/where.py RUN_FOLDER_OR_LOG... [--top N]: where the time in UI tests went, from the steps XCTest writes in the log.

Takes ios-slim's run folders (.ios-slim/runs/DATE-PID) or a saved log: xcodebuild test ... > test.log. Not one made with
-parallel-testing-enabled YES: that has no steps. Prints the seconds by kind, a line per run if there are several, the
slowest tests, and the elements waited for longest with what came just before. The kinds:

  launching  opening the app, until it is idle
  waiting    the same element looked at again and again (`exists` twice in a row, or three looks of any kind), or XCTest's
             own wait, up to the last look. XCTest's own takes its first look after a second, even if the element is there.
  looks      an element looked at once, and the look that ended a wait
  taps, typing, swipes    with finding the element and waiting for the app to be idle ("idle") before and after
  the rest   set up, tear down, screenshots, activities of your own

The time from one step to the next counts for the first, so a sleep() after a tap counts as the tap. Example:

    2 UI tests, 21.3 s; 1 more never finished, left out
                seconds  share  times  median   idle
    launching      11.0    52%      2    5.50    3.0
    waiting         3.6    17%      3    1.00
    looks           0.4     2%      4    0.10
    ...
    1 of 3 waits ended at XCTest's own first look, a second in: 1.0 s, however soon the element was there

    slowest tests     all  launching  waiting    looks     taps   typing   swipes  the rest
                     12.3        6.0      3.0      0.3      2.0      0.7      0.0       0.3  ShopUITests/CartTests/testCheckout
                      9.0        5.0      0.6      0.1      1.0      0.0      2.0       0.3  ShopUITests/SearchTests/testEmpty
    ...
    longest waits   times  average  for                                       just before
               2.0      1      2.0  "receipt" StaticText                      Tap "pay" Button (2.0)
               1.0      1      1.0  "cart" Button                             opening the app (1.0)
"""
import argparse, collections, re, statistics

import runs

KINDS = ["launching", "waiting", "looks", "taps", "typing", "swipes", "the rest"]
STARTS = [("launching", r"(Open|Launch|Activate|Terminate) \S+\.\S+$|Setting up automation"), ("waiting", r"Waiting [\d.]+s for "),
          ("swipes", r"Swipe |Scroll |Pinch |Rotate |Press .* drag"), ("typing", r"Type "),
          ("taps", r"(Tap|Double tap|Triple tap|Two-finger tap|Press|Long press) "),
          ("looks", r"Checking existence of |Find |Get (number of matches|all elements)|Requesting snapshot")]
# XCTest writes these without indenting them, in the middle of a tap.
ASIDE = re.compile(r"Application is configured to|Ignoring failure to")
# XCTest's own tap never has one of these inside, so what does is an activity somebody named "Tap the button".
OWN_STEP = re.compile(r"(Tap|Double tap|Type|Swipe|Press) |Waiting [\d.]+s for |Checking existence of |Open \S+\.\S+$")
IDLE = re.compile(r"Wait for .* to idle$")
Piece = collections.namedtuple("Piece", "kind seconds text before idle own", defaults=(0, False))   # own: XCTest's first look ended it


def blocks(attempt):
    """[kind, start, end, depth, text, inner steps], one after the other."""
    out = []
    for at, depth, text in attempt.steps:
        if ASIDE.match(text):
            continue
        if out and out[-1][0] != "the rest" and depth > out[-1][3]:
            if out[-1][0] == "waiting" or not OWN_STEP.match(text):
                out[-1][5].append((at, text))
                continue
            out[-1][0] = "the rest"
        if out:
            out[-1][2] = at
        out.append([next((k for k, r in STARTS if re.match(r, text)), "the rest"), at if out else 0.0, 0, depth, text, []])
    if out:
        out[-1][2] = max(attempt.seconds, out[-1][1])
    return out


def element(text):
    text = re.sub(r"^(Checking existence of |Find the |Find: |Get number of matches for: |Waiting [\d.]+s for )", "", text)
    return re.sub(r" to not exist$", " to go", re.sub(r" to exist$", "", text)).strip("`")


def pieces(attempt):
    out, rows, before = [], blocks(attempt), "the test's start"
    while rows:
        kind, start, end, _, text, inner = rows.pop(0)
        name = element(text)
        if kind == "waiting":
            looks = [at for at, s in inner if s.startswith("Checking existence")]
            last = looks[-1] if looks else end
            out += [Piece(kind, last - start, name, before, 0, len(looks) == 1), Piece("looks", end - last, name, before)][:1 + bool(looks)]
        elif kind == "looks":
            same = [(start, end, text)]
            while rows and rows[0][0] == "looks" and element(rows[0][4]) == name:
                same.append((rows[0][1], rows[0][2], rows.pop(0)[4]))
            if len(same) > 2 or sum(s.startswith("Checking") for _, _, s in same) > 1:
                out.append(Piece("waiting", same[-1][0] - start, name, before))
                same = same[-1:]
            out += [Piece("looks", b - a, name, before) for a, b, _ in same]
        else:
            steps = [(start, text)] + inner + [(end, "")]
            out.append(Piece(kind, end - start, text, before, sum(b[0] - a[0] for a, b in zip(steps, steps[1:]) if IDLE.search(a[1]))))
            if kind != "the rest":
                before = "opening the app" if kind == "launching" else text
    return out


def table(title, rows):
    print(f"\n{title:<14}{'all':>7}  " + "  ".join(f"{k:>7}" for k in KINDS))
    for found, times, name in rows:
        spent = [sum(x.seconds for x in found if x.kind == k) / times for k in KINDS]
        print(f"{'':14}{sum(spent):7.1f}  " + "  ".join(f"{s:{max(7, len(k))}.1f}" for k, s in zip(KINDS, spent)) + f"  {name}")


def main():
    p = argparse.ArgumentParser(prog="bench/where.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("paths", nargs="+", metavar="RUN_FOLDER_OR_LOG")
    p.add_argument("--top", type=int, default=10, help="how many tests and elements to list")
    a = p.parse_args()
    by_run, by_test, by_element, lost = [], collections.defaultdict(list), collections.defaultdict(list), 0
    for run in runs.load_all(a.paths):
        cut = [(t, pieces(t)) for t in run.attempts]
        cut = [(t, found) for t, found in cut if any(x.kind != "the rest" for x in found)]   # not the unit tests
        lost += sum(t.state == "lost" for t, _ in cut)
        by_run.append(([x for t, found in cut if t.state != "lost" for x in found], 1, run.name))
        for t, found in cut:
            if t.state != "lost":
                by_test[t.test].append(found)
    everything = [x for found, _, _ in by_run for x in found]
    if not everything:
        raise SystemExit('no finished UI test with steps in it (lines like "    t =     1.23s Tap ..."). Parallel testing leaves them out')
    total = sum(x.seconds for x in everything) or 1
    print(f"{sum(map(len, by_test.values()))} UI tests, {total:.1f} s" + (f"; {lost} more never finished, left out" if lost else ""))
    print(f"{'':10}{'seconds':>9}{'share':>7}{'times':>7}{'median':>8}{'idle':>7}")
    for kind in KINDS:
        some = [x.seconds for x in everything if x.kind == kind]
        idle = sum(x.idle for x in everything if x.kind == kind)
        if some:
            spent = sum(some)
            print(f"{kind:10}{spent:9.1f}{100 * spent / total:6.0f}%{len(some):7}{statistics.median(some):8.2f}"
                  + (f"{idle:7.1f}" if idle else ""))
    waits = [x for x in everything if x.kind == "waiting"]
    own = [x.seconds for x in waits if x.own]
    if own:
        print(f"{len(own)} of {len(waits)} waits ended at XCTest's own first look, a second in: "
              f"{sum(own):.1f} s, however soon the element was there")
    if len(by_run) > 1:
        table("runs", by_run)
    rows = []
    for name, attempts in by_test.items():
        label = f"{name} (average of {len(attempts)})" if len(attempts) > 1 else name
        rows.append(([x for attempt in attempts for x in attempt], len(attempts), label))
    table("slowest tests", sorted(rows, key=lambda r: -sum(x.seconds for x in r[0]) / r[1])[:a.top])
    for x in waits:
        by_element[x.text].append(x)
    print(f"\n{'longest waits':<14}{'times':>7}{'average':>9}  {'for':<40}  just before" if waits else "\nno waits")
    for name, some in sorted(by_element.items(), key=lambda kv: -sum(x.seconds for x in kv[1]))[:a.top]:
        spent, before = sum(x.seconds for x in some), collections.Counter()
        for x in some:
            before[x.before] += x.seconds
        print(f"{spent:14.1f}{len(some):7}{spent / len(some):9.1f}  {runs.short(name, 40):<40}  "
              + "; ".join(f"{runs.short(b, 45)} ({s:.1f})" for b, s in before.most_common(2)))


if __name__ == "__main__":
    main()
