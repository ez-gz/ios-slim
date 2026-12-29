#!/bin/bash
# Usage: bench/plain.sh [ROUNDS]
# The chart in the README: the Demo's tests with plain Xcode on a new simulator, and with ios-slim and all it has, in turns.
#   xcode       xcodebuild test
#   xcode-2     the same with Xcode's own parallel testing, on 2 clones of the simulator
#   unchanged   ios-slim test --without session, on 1 simulator: what a project gets that changes nothing
#   ios-slim    ios-slim test --animations off, on 1 simulator (the Demo has kit/SlimReset.swift)
#   ios-slim-2  the same on 2 simulators
# Each has one run that doesn't count, for the build and the simulators' first boot. About 12 minutes a round (3 by default). It makes a
# simulator and deletes it, and takes up to 3 at a time, so keep other work off the Mac. KINDS="xcode ios-slim" picks some, and
# SCHEME=DemoUIKit the same app made with UIKit.
set -uo pipefail
if [[ ${1:-3} != [1-9] ]]; then sed -n '2,/^[^#]/ { /^#/s/^# \{0,1\}//p; }' "$0"; exit 2; fi
here=$(cd "$(dirname "$0")" && pwd); rounds=${1:-3}; read -ra kinds <<< "${KINDS:-xcode xcode-2 unchanged ios-slim ios-slim-2}"
cd "$here/../examples/Demo" || exit 1
out=$(mkdir -p "$here/results" && mktemp -d "$here/results/plain-$(date +%Y%m%d-%H%M%S).XXXXXX")
scheme=${SCHEME:-Demo}
{ echo "$scheme"; sw_vers; xcodebuild -version; sysctl -n machdep.cpu.brand_string hw.memsize; } > "$out/mac.txt"

# The same kind of iPhone and iOS that ios-slim uses, as Xcode makes it.
id=$(../../bin/ios-slim run -- /bin/sh -c 'echo "$SIM_UDID"' | tail -1)
read -r type runtime < <(xcrun simctl list devices -j | /usr/bin/python3 -c 'import json, sys
for runtime, some in json.load(sys.stdin)["devices"].items():
    for one in some:
        if one["udid"] == sys.argv[1]: print(one["deviceTypeIdentifier"], runtime)' "$id")
plain=$(xcrun simctl create "plain Xcode" "$type" "$runtime") || exit 1
trap 'xcrun simctl shutdown "$plain" 2>/dev/null; xcrun simctl delete "$plain"; [ "$scheme" = Demo ] || rm -f .ios-slim.json' EXIT
[ "$scheme" = Demo ] || echo "{\"scheme\": \"$scheme\"}" > .ios-slim.json

one() {   # its kind, and the round
  local log="$out/$1-$2.txt" start=$SECONDS code
  local xcode=(xcodebuild test -project Demo.xcodeproj -scheme "$scheme" -destination "id=$plain" -derivedDataPath "$out/build")
  case $1 in
    xcode) "${xcode[@]}" -parallel-testing-enabled NO ;;
    xcode-2) "${xcode[@]}" -parallel-testing-enabled YES -parallel-testing-worker-count 2 ;;
    unchanged) ../../bin/ios-slim test --without session --lanes 1 ;;
    ios-slim) ../../bin/ios-slim test --animations off --lanes 1 ;;
    ios-slim-2) ../../bin/ios-slim test --animations off --lanes 2 ;;
  esac > "$log" 2>&1
  code=$?
  printf '%s\t%s\t%s s\texit %s\tload %s\n' "$1" "$2" $((SECONDS - start)) "$code" \
    "$(sysctl -n vm.loadavg | cut -d' ' -f2)" | tee -a "$out/runs.txt"
}

xcrun simctl bootstatus "$plain" -b > /dev/null
for kind in "${kinds[@]}"; do one "$kind" warm-up; done
for ((i = 0; i < rounds; i++)); do
  for ((k = 0; k < ${#kinds[@]}; k++)); do one "${kinds[(i + k) % ${#kinds[@]}]}" $((i + 1)); done
done
echo
for kind in "${kinds[@]}"; do
  awk -F '\t' -v kind="$kind" '$1 == kind && $2 != "warm-up" { n++; sum += $3; all = all " " $3 + 0; bad += $4 != "exit 0" }
    END { printf "%-11s %4.0f s on average (%s ), %d failed\n", kind, sum / n, all, bad }' "$out/runs.txt"
done | tee "$out/result.txt"
rm -rf "$out/build"
echo "Logs: $out"
