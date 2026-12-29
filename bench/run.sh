#!/bin/bash
# Usage: bench/run.sh [ROUNDS] [TEST...]
# Warm up one slim simulator, then run the same tests four ways, in rotating order:
#   stock      as Xcode would run them (--without all)
#   unchanged  with ios-slim, but without app reuse (--without session)
#   still      like unchanged, with animations off
#   kit        with animations off and app reuse if the project uses kit/SlimReset.swift
# The Demo UI tests take about 7 minutes per round (28 minutes by default), plus warm-up.
# Keep other work off the Mac while measuring. A different suite may take longer.
#
# For your own project: PROJECT="/path/to/project" bench/run.sh 4 MyAppUITests
# With PROJECT set and no TEST selectors, run the scheme's full test suite.
# Read the detailed comparisons and raw logs in bench/results/. Paste the final table into an issue.

set -euo pipefail
if [[ ${1:-} == --help || ${1:-} == -h ]]; then
  sed -n '2,/^[^#]/ { /^#/s/^# \{0,1\}//p; }' "$0"
  exit 0
fi
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd); python=${PYTHON:-/usr/bin/python3}
rounds=${1:-4}; shift || true
if [[ ! $rounds =~ ^[1-9][0-9]*$ ]]; then
  echo "ROUNDS must be a positive whole number. See bench/run.sh --help." >&2
  exit 2
fi
if [[ -n ${PROJECT:-} ]]; then
  CDPATH= cd -- "$PROJECT"
  echo "One warm-up, then $rounds rounds of four runs on one simulator. Allow about $((rounds * 4)) times one test run, plus warm-up."
else
  CDPATH= cd -- "$here/../examples/Demo"
  if [[ $# == 0 ]]; then set -- DemoUITests; fi
  echo "One warm-up, then $rounds rounds of four Demo runs on one simulator (about $((rounds * 7)) minutes, plus warm-up)."
fi
echo "Each round compares stock Xcode tests with ios-slim, then with animations off, then with app reuse if available."
mkdir -p "$here/results"
out=$(mktemp -d "$here/results/$(date +%Y%m%d-%H%M%S).XXXXXX")
mkdir -p "$out"/{stock,unchanged,still,kit}
ios-slim() { "$python" "$here/../bin/ios-slim" "$@"; }
latest_run() {
  local path latest=
  for path in .ios-slim/runs/*; do
    if [[ -d $path ]]; then latest=$path; fi
  done
  printf '%s' "$latest"
}
one() {
  local kind=$1 round=$2; shift 2
  local how=(--lanes 1)
  case $kind in
    stock) how+=(--without all) ;;
    unchanged) how+=(--animations on --without session) ;;
    still) how+=(--animations off --without session) ;;
    kit) how+=(--animations off) ;;
  esac
  local before run elapsed start=$SECONDS status=passed log="$out/$round-$kind.txt"
  before=$(latest_run)
  if ! ios-slim test "${how[@]}" "$@" > "$log" 2>&1; then status=failed; fi
  elapsed=$((SECONDS - start))
  run=$(latest_run)
  # A build failure can leave an older run as the latest one.
  if [[ $run != "$before" && -d $run ]]; then
    cp -R "$run" "$out/$kind/"
    if [[ ! -f $run/result.json ]]; then status=failed; fi
  else
    status=failed
  fi
  if [[ $status == failed ]]; then
    failed=1
    echo "Round $round, $kind failed. See $log. Continuing."
  fi
  local reading
  reading=$(cd "$here/.." && "$python" -c 'from ios_slim import machine; print(machine.line(machine.reading()))') ||
    reading="machine reading unavailable"
  printf '%s\t%s\t%s\t%s\n' "$kind" "$status" "$elapsed" "$reading" | tee -a "$out/runs.txt"
}
{
  sw_vers
  xcodebuild -version
  sysctl -n machdep.cpu.brand_string hw.memsize
  git -C "$here" rev-parse HEAD || true
} > "$out/mac.txt" 2>&1
failed=0
if ! ios-slim test --lanes 1 "$@" > "$out/first.txt" 2>&1; then
  failed=1
  echo "Warm-up failed. See $out/first.txt. Continuing."
fi
kinds=(stock unchanged still kit)
for ((i = 0; i < rounds; i++)); do
  for ((k = 0; k < 4; k++)); do one "${kinds[(i + k) % 4]}" "$((i + 1))" "$@"; done
done
for kind in unchanged still kit; do
  printf '\nstock against %s\n' "$kind"
  if grep -Eq "^(stock|$kind)"$'\tfailed\t' "$out/runs.txt"; then
    echo "At least one run failed. Check the test outcomes and run counts before comparing times."
  fi
  "$python" "$here/compare.py" "$out/stock" -- "$out/$kind" 2>&1 || true
done | tee "$out/compare.txt"
printf '\nLogs and detailed comparisons: %s\nMedian elapsed time is for passed invocations only, including any queue and build time.\n\n' \
  "$out"
"$python" - "$out/runs.txt" <<'PY' | tee "$out/result.txt"
import statistics, sys

rows = {kind: {"passed": [], "failed": []} for kind in ("stock", "unchanged", "still", "kit")}
with open(sys.argv[1]) as log:
    for line in log:
        kind, status, seconds, _ = line.split("\t", 3)
        rows[kind][status].append(int(seconds))

print("| Mode | Passed | Failed | Median elapsed (s) |")
print("| --- | ---: | ---: | ---: |")
for kind, states in rows.items():
    passed, failed = states["passed"], states["failed"]
    elapsed = f"{statistics.median(passed):.1f}" if passed else "-"
    print(f"| {kind} | {len(passed)} | {len(failed)} | {elapsed} |")
PY
exit "$failed"
