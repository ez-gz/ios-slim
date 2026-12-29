#!/bin/bash
# Usage: bench/agents.sh [ROUNDS]
# Three agents start their tests at the same moment, each in its own copy of another app: the Demo, the Demo in UIKit, and two classes of
# Controls. How long until each has its result?
#   together    xcodebuild test, all on one simulator: agents that don't know of each other. One round is enough: it shows what breaks
#   each        xcodebuild test, each on a simulator of its own, as Xcode makes it: what a tool gives that only lends simulators
#   each-slim   the same on slim simulators
#   unchanged   ios-slim test --without session: what projects get that change nothing
#   ios-slim    ios-slim test --animations off (Controls has no kit/SlimReset.swift, the other two have)
# Each has one run that doesn't count, for the builds. It makes three simulators and deletes them, and ios-slim needs three lanes. About
# 20 minutes a round (3 by default): keep other work off the Mac, which the simulators as Xcode makes them load heavily at first.
# KINDS="each ios-slim" picks some.
set -uo pipefail
if [[ ${1:-3} != [1-9] ]]; then sed -n '2,/^[^#]/ { /^#/s/^# \{0,1\}//p; }' "$0"; exit 2; fi
here=$(cd "$(dirname "$0")" && pwd); rounds=${1:-3}; read -ra kinds <<< "${KINDS:-each each-slim unchanged ios-slim}"
slim=$here/../bin/ios-slim; limit=900
folders=(Demo Demo Controls); schemes=(Demo DemoUIKit Controls)
only=("" "" "ControlsUITests/UIKitSheetsUITests ControlsUITests/SwiftUIListsUITests")
out=$(mkdir -p "$here/results" && mktemp -d "$here/results/agents-$(date +%Y%m%d-%H%M%S).XXXXXX")
{ sw_vers; xcodebuild -version; sysctl -n machdep.cpu.brand_string hw.memsize; } > "$out/mac.txt"

id=$("$slim" run -- /bin/sh -c 'echo "$SIM_UDID"' | tail -1)
read -r type runtime < <(xcrun simctl list devices -j | /usr/bin/python3 -c 'import json, sys
for runtime, some in json.load(sys.stdin)["devices"].items():
    for one in some:
        if one["udid"] == sys.argv[1]: print(one["deviceTypeIdentifier"], runtime)' "$id")
plain=(); work=$(mktemp -d) || exit 1
trap 'for one in "${plain[@]}"; do xcrun simctl shutdown "$one" 2>/dev/null; xcrun simctl delete "$one"; done; rm -rf "$work"' EXIT
trap 'exit 130' INT TERM
for a in 0 1 2; do
  plain+=("$(xcrun simctl create "plain agent $((a + 1))" "$type" "$runtime")") || exit 1
  mkdir -p "$work/$a/examples"; cp -R "$here/../kit" "$work/$a"; cp -R "$here/../examples/${folders[a]}" "$work/$a/examples"
  echo "{\"scheme\": \"${schemes[a]}\"}" > "$work/$a/examples/${folders[a]}/.ios-slim.json"
done
for one in "${plain[@]}"; do xcrun simctl bootstatus "$one" -b > /dev/null; done

said() { grep -cE "^Test [Cc]ase .* $1|Test [^ ]+\(\) $1 after" "$2"; }   # XCTest's lines, and Swift Testing's

agent() {   # the kind, the round, and which of the three
  local a=$3 log="$out/$1-$2-${schemes[$3]}.txt" start=$SECONDS code tests names
  cd "$work/$a/examples/${folders[a]}" || return
  read -ra names <<< "${only[a]}"
  local xcode=(xcodebuild test -project "${folders[a]}.xcodeproj" -scheme "${schemes[a]}" -derivedDataPath "$work/$a/build"
    -parallel-testing-enabled NO ${names[@]+"${names[@]/#/-only-testing:}"})
  case $1 in
    together) perl -e 'alarm shift; exec @ARGV' $limit "${xcode[@]}" -destination "id=${plain[0]}" ;;
    each) perl -e 'alarm shift; exec @ARGV' $limit "${xcode[@]}" -destination "id=${plain[a]}" ;;
    each-slim) "$slim" run -- /bin/sh -c 'exec "$@" -destination "id=$SIM_UDID"' - "${xcode[@]}" ;;
    unchanged) "$slim" test ${names[@]+"${names[@]}"} --without session ;;
    ios-slim) "$slim" test ${names[@]+"${names[@]}"} --animations off ;;
  esac > "$log" 2>&1
  code=$?
  tests=$(grep -E '^[0-9]+ passed, ' "$log" | tail -1 | cut -d, -f1,2)   # ios-slim says it, Xcode's have to be counted
  [ -n "$tests" ] || tests="$(said passed "$log") passed, $(said failed "$log") failed"
  printf '%s\t%s\t%s\t%s s\texit %s\t%s\n' "$1" "$2" "${schemes[a]}" $((SECONDS - start)) "$code" "$tests" | tee -a "$out/runs.txt"
}
all() {   # the kind and the round: the three at once
  local a; for a in 0 1 2; do agent "$1" "$2" $a & done; wait
}

for kind in "${kinds[@]}"; do all "$kind" warm-up; done
for ((i = 0; i < rounds; i++)); do
  for ((k = 0; k < ${#kinds[@]}; k++)); do all "${kinds[(i + k) % ${#kinds[@]}]}" $((i + 1)); done
done
echo
for kind in "${kinds[@]}"; do
  awk -F '\t' -v kind="$kind" '$1 == kind && $2 != "warm-up" { n++; sum += $4; if ($4 + 0 > last[$2]) last[$2] = $4 + 0
      bad += $5 != "exit 0" }
    END { for (r in last) { rounds++; ends += last[r]; all = all " " last[r] }
      printf "%-10s an agent waited %4.0f s on average, the last one %4.0f s (%s ), %d of %d runs failed\n",
        kind, sum / n, ends / rounds, all, bad, n }' "$out/runs.txt"
done | tee "$out/result.txt"
echo "Logs: $out"
