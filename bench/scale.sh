#!/bin/bash
# Usage: bench/scale.sh [MOST]
# How much do more simulators bring, and where does it stop? The 71 tests of examples/Controls on 1 to MOST simulators (6 by default):
#   xcode      xcodebuild test -parallel-testing-enabled YES, which makes its own copies of a simulator as Xcode makes it
#   unchanged  ios-slim test --without session --share tests
#   ios-slim   ios-slim test --animations off --share tests
# One more at a time. A kind stops there once the Mac was in trouble: critical memory pressure, under 12% of memory free, or 3 GB more
# swapped, twice in 5 s; that run is stopped and marked. About 2.5 hours for 6: nobody should need the Mac meanwhile.
# Every run starts with all of these simulators off, so each time has their boots in it. It works in a home of its own, without ios-slim's
# usual limits, and deletes the simulators it made.
# KINDS="xcode ios-slim" picks some, ONLY="ControlsUITests/CatalogUITests" some tests, and ROUNDS=2 does it all twice.
# BEFORE=command runs before each measurement and AFTER=command after it: for borrowing simulators from another queue.
set -uo pipefail
if [[ ${1:-6} != [1-9] ]]; then sed -n '2,/^[^#]/ { /^#/s/^# \{0,1\}//p; }' "$0"; exit 2; fi
here=$(cd "$(dirname "$0")" && pwd); most=${1:-6}; read -ra kinds <<< "${KINDS:-xcode unchanged ios-slim}"; read -ra only <<< "${ONLY:-}"
out=$(mkdir -p "$here/results" && mktemp -d "$here/results/scale-$(date +%Y%m%d-%H%M%S).XXXXXX"); slim=$here/../bin/ios-slim
cd "$here/../examples/Controls" || exit 1
{ sw_vers; xcodebuild -version; sysctl -n machdep.cpu.brand_string hw.memsize; } > "$out/mac.txt"
export IOS_SLIM_HOME; IOS_SLIM_HOME=$(mktemp -d)
echo "{\"lanes\": $most, \"idle\": 0, \"free\": 0, \"off\": 0}" > "$IOS_SLIM_HOME/config.json"
ours() { xcrun simctl list devices | sed -n 's/^ *ios-slim [0-9]* (\([0-9A-F-]*\)).*/\1/p'; }
before=$(ours); copies=~/Library/Developer/XCTestDevices   # where Xcode keeps its copies

id=$("$slim" run -- /bin/sh -c 'echo "$SIM_UDID"' | tail -1)
read -r type runtime < <(xcrun simctl list devices -j | /usr/bin/python3 -c 'import json, sys
for runtime, some in json.load(sys.stdin)["devices"].items():
    for one in some:
        if one["udid"] == sys.argv[1]: print(one["deviceTypeIdentifier"], runtime)' "$id")
plain=$(xcrun simctl create "plain scale" "$type" "$runtime") || exit 1
running=
trap leave EXIT; trap 'exit 130' INT TERM

leave() {
  local one
  [ -z "$running" ] || stop "$running"
  all_off
  for one in $(cloned); do xcrun simctl --set "$copies" delete "$one"; done
  xcrun simctl delete "$plain"
  for one in $(ours); do [[ $before == *$one* ]] || xcrun simctl delete "$one"; done
  rm -rf "$IOS_SLIM_HOME" "$out/build"
}
cloned() {
  [ ! -d "$copies" ] || xcrun simctl --set "$copies" list devices | sed -n 's/^ *Clone [0-9]* of plain scale (\([0-9A-F-]*\)).*/\1/p'
}
all_off() {
  local one
  for one in $(cloned); do xcrun simctl --set "$copies" shutdown "$one" 2>/dev/null; done
  for one in "$plain" $(ours); do xcrun simctl shutdown "$one" 2>/dev/null; done
}

below() { local c; for c in $(pgrep -P "$1"); do below "$c"; echo "$c"; done; }
stop() { local all; all="$1 $(below "$1")"; kill -TERM $all 2>/dev/null; sleep 5; kill -KILL $all 2>/dev/null; }
swapped() { sysctl -n vm.swapusage | sed 's/.*used = \([0-9]*\).*/\1/'; }
free() { memory_pressure | sed -n 's/.*free percentage: \([0-9]*\)%.*/\1/p'; }

xcode_said() {   # from its result: in its log some lines are broken by others
  xcrun xcresulttool get test-results summary --compact --path "$1" 2>/dev/null | /usr/bin/python3 -c 'import json, sys
print("{passedTests} passed, {failedTests} failed".format(**json.load(sys.stdin)))' 2>/dev/null
}

one() {   # the kind, how many simulators, the round. Fails if the Mac was in trouble
  local log="$out/$1-$2-$3.txt" result="$out/$1-$2-$3.xcresult" n=$2
  local start code bad=0 least=100 level now first said xcode took used
  xcode=(xcodebuild test -project Controls.xcodeproj -scheme Controls -destination "id=$plain" -derivedDataPath "$out/build"
    -resultBundlePath "$result" -parallel-testing-enabled YES -parallel-testing-worker-count "$n" ${only[@]+"${only[@]/#/-only-testing:}"})
  [ -z "${BEFORE:-}" ] || $BEFORE
  all_off; sleep 10
  first=$(swapped); start=$SECONDS
  case $1 in
    xcode) "${xcode[@]}" ;;
    unchanged) "$slim" test ${only[@]+"${only[@]}"} --without session --share tests --lanes "$n" ;;
    ios-slim) "$slim" test ${only[@]+"${only[@]}"} --animations off --share tests --lanes "$n" ;;
  esac > "$log" 2>&1 &
  running=$!
  while kill -0 $running 2>/dev/null; do
    level=$(sysctl -n kern.memorystatus_vm_pressure_level); now=$(free); now=${now:-100}; ((now < least)) && least=$now
    if ((level >= 4 || now < 12 || $(swapped) > first + 3000)); then bad=$((bad + 1)); else bad=0; fi
    if ((bad >= 2)); then stop $running; break; fi
    sleep 2.5
  done
  wait $running; code=$?; running=; took=$((SECONDS - start))
  if ((bad >= 2)); then code=trouble; fi
  said=$(grep -E '^[0-9]+ passed, ' "$log" | tail -1 | cut -d, -f1,2)
  [ -n "$said" ] || said=$(xcode_said "$result")
  rm -rf "$result"
  used=$(sed -n 's/^[0-9]* passed, .* on \([0-9]*\) simulators*.*/\1/p' "$log" | tail -1)
  [ -n "$used" ] || used=$(grep -oE "'(Clone [0-9]+ of )?plain scale" "$log" | sort -u | grep -c .)
  printf '%s\t%s\t%s\t%s s\texit %s\t%s\tused %s\tleast free %s%%\tswapped %s MB\n' "$1" "$n" "$3" "$took" "$code" "$said" "$used" \
    "$least" $(($(swapped) - first)) | tee -a "$out/runs.txt"
  [ -z "${AFTER:-}" ] || $AFTER
  [ "$code" != trouble ]
}

xcrun simctl bootstatus "$plain" -b > /dev/null
for kind in "${kinds[@]}"; do one "$kind" "$most" warm-up; done   # builds, and makes the simulators and Xcode's copies
ended=" "
for ((round = 1; round <= ${ROUNDS:-1}; round++)); do
  for ((n = 1; n <= most; n++)); do
    for kind in "${kinds[@]}"; do
      [[ $ended == *" $kind "* ]] || one "$kind" $n $round || ended+="$kind "
    done
  done
done
echo "Logs: $out"
