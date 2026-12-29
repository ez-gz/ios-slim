#!/usr/bin/python3
"""bench/compare.py BEFORE... -- AFTER... [--top N]: did a change make the tests faster, or is it noise?

Each side is several runs of the same tests: ios-slim's run folders, folders of them, or saved logs of `xcodebuild test`. Give
at least four a side, taken in turns (before, after, before, after): a Mac that got busier in between looks like a change.

Prints which tests ran or passed on one side only, then the time in tests: the median of each side's runs, with the lowest
and highest. Only tests that passed in every run of both sides count. What a stalled try cost is not in it; the wall time,
which only ios-slim's folders have, includes it. Then the verdict, and the tests that changed most.

The noise is how much runs of the same side differ. The verdict comes from the runs' order (an exact Mann-Whitney test): if
the change did nothing, how often would the two sides come this far apart by luck? Under 1 in 20 is called bigger than the
noise. Three runs a side can't get there: even fully apart is 1 in 10. Example:

    before: 4 runs, after: 4 runs, 2 tests passed in all of them
    DIFFERENT TESTS: these are not the same work
      ShopUITests/SearchTests/testVoice: before not run; after passed
    1 more did not pass in every run, on both sides alike, and are left out of the times

                              before                  after   change
    in tests        23.4 (23.2-23.5)       16.8 (16.4-16.9)     -28%
    wall            30.1 (29.1-74.0)       22.7 (22.2-26.9)     -25%
    FASTER by 6.6 s in tests, and that is bigger than the noise: luck does this 1 time in 35.

    * 1 of 2 tests changed by more than their noise; luck alone would give about 0.1
    *     17.1 (16.8-17.6)      10.3 (10.1-10.9)      -6.8 s  ShopUITests/CartTests/testCheckout
             6.2 (5.9-6.6)         6.2 (6.0-6.7)      +0.0 s  ShopUITests/SearchTests/testEmpty
"""
import argparse, functools, math, statistics, sys

import runs


@functools.lru_cache(None)
def ways(n, m, u):
    """Orders of n and m runs in which `u` pairs are the wrong way round."""
    if u < 0 or n == 0 or m == 0:
        return int(u == 0)
    return ways(n - 1, m, u - m) + ways(n, m - 1, u)


def chance(n, m, wrong):
    """How often sets of n and m runs with no difference between them have this few pairs the wrong way round, or fewer."""
    return min(1.0, 2 * sum(ways(n, m, u) for u in range(wrong + 1)) / math.comb(n + m, n))


def luck(a, b):
    wrong = sum((x > y) + (x == y) / 2 for x in a for y in b)
    return chance(len(a), len(b), math.ceil(min(wrong, len(a) * len(b) - wrong)))


def spread(values):
    return f"{statistics.median(values):.1f} ({min(values):.1f}-{max(values):.1f})"


def outcome(side, test):
    states = [r.states().get(test) for r in side]
    words = [(s or "not run") + ("" if n == len(side) else f" in {n} of {len(side)}")
             for s in ("passed", "failed", "skipped", None) for n in [states.count(s)] if n]
    return ", ".join(words[1:] if len(words) > 1 and words[0].startswith("passed") else words)


def verdict(a, b):
    diff, by_luck = statistics.median(b) - statistics.median(a), luck(a, b)
    what = f"{'FASTER' if diff < 0 else 'SLOWER'} by {abs(diff):.1f} s in tests"
    if min(len(a), len(b)) < 2:
        return f"CAN'T SAY: {what}, but one run on a side doesn't show how much runs differ anyway. Take at least four of each."
    if by_luck <= 0.05 and diff:
        return f"{what}, and that is bigger than the noise: luck does this 1 time in {1 / by_luck:.0f}."
    if max(a) < min(b) or max(b) < min(a):
        return (f"PROBABLY {what}: the two sides don't overlap, but with this few runs "
                f"luck does that 1 time in {1 / by_luck:.0f}. Take more.")
    return f"NOT BIGGER THAN THE NOISE: {what}, and luck does as much {100 * by_luck:.0f}% of the time."


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                usage="bench/compare.py BEFORE... -- AFTER... [--top N]")
    p.add_argument("--top", type=int, default=15, help="how many tests to list")
    a, given = p.parse_known_args([x if x != "--" else "=" for x in sys.argv[1:]])   # argparse has its own idea of "--"
    if given.count("=") != 1 or given[0] == "=" or given[-1] == "=":
        p.error("give the runs before, then --, then the runs after")
    cut = given.index("=")
    before, after = runs.load_all(given[:cut]), runs.load_all(given[cut + 1:])
    both = before + after
    runs.same_names(both)
    names = sorted({x.test for r in both for x in r.attempts})
    states = [r.states() for r in both]
    shared = [n for n in names if all(s.get(n) == "passed" for s in states)]
    print(f"before: {len(before)} run{'s' * (len(before) != 1)}, after: {len(after)} run{'s' * (len(after) != 1)}, "
          f"{len(shared)} tests passed in all of them")
    changed = [(n, outcome(before, n), outcome(after, n)) for n in names]
    changed.sort(key=lambda c: "failed" not in c[1] + c[2])
    differ = [f"  {n}: before {x}; after {y}" for n, x, y in changed if x != y]
    if differ:
        more = f"\n  and {len(differ) - 12} more" if len(differ) > 12 else ""
        print("DIFFERENT TESTS: these are not the same work\n" + "\n".join(differ[:12]) + more)
    left = len(names) - len(shared) - len(differ)
    if left:
        print(f"{left} more did not pass in every run, on both sides alike, and are left out of the times")
    starts = [[r.began for r in side if r.began] for side in (before, after)]
    if all(starts) and (max(starts[0]) < min(starts[1]) or max(starts[1]) < min(starts[0])):
        print("The runs were not taken in turns: whatever else changed on the Mac in between is in the difference too")
    if not shared:
        raise SystemExit("nothing to compare")
    times = {n: [] for n in shared}
    for r in both:
        for n in shared:
            times[n].append(statistics.median(x.seconds for x in r.attempts if x.test == n and x.state == "passed"))
    n = len(before)
    rows = [("in tests", [sum(times[t][i] for t in shared) for i in range(len(both))])]
    if all(r.result.get("seconds") for r in both):
        rows.append(("wall", [r.result["seconds"] for r in both]))
    print(f"\n{'':9} {'before':>22} {'after':>22} {'change':>8}")
    for name, all_ in rows:
        x, y = statistics.median(all_[:n]), statistics.median(all_[n:])
        print(f"{name:9} {spread(all_[:n]):>22} {spread(all_[n:]):>22} {100 * (y / x - 1) if x else 0:+7.0f}%")
    lanes = [sorted({r.result.get("lanes", 0) for r in side}) for side in (before, after)]
    if len(rows) > 1 and lanes[0] != lanes[1]:
        print(f"The wall times are from different numbers of simulators: {lanes[0]} before, {lanes[1]} after")
    print(verdict(rows[0][1][:n], rows[0][1][n:]))
    sure = {t for t in shared if luck(times[t][:n], times[t][n:]) <= 0.05}
    false = max([c for c in (chance(n, len(after), u) for u in range(n * len(after))) if c <= 0.05], default=0)
    print(f"\n* {len(sure)} of {len(shared)} tests changed by more than their noise; luck alone would give about {false * len(shared):.1f}"
          if false else "\nToo few runs to say which single tests changed. The biggest differences:")
    for t in sorted(shared, key=lambda t: -abs(statistics.median(times[t][n:]) - statistics.median(times[t][:n])))[:a.top]:
        x, y = times[t][:n], times[t][n:]
        print(f"{'*' if t in sure else ' '} {spread(x):>20} {spread(y):>21} {statistics.median(y) - statistics.median(x):+9.1f} s  {t}")


if __name__ == "__main__":
    main()
