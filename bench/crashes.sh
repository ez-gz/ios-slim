#!/bin/bash
# Usage: bench/crashes.sh
# Does a crash on one simulator fail the tests on another? Two simulators, the same app on both: examples/Controls runs 13 of its tests
# on one, and the app is killed three times, as a crash would (SIGABRT). About 4 minutes.
#   stock, elsewhere     killed on the other simulator, ios-slim test --without all: how Xcode behaves
#   ios-slim, elsewhere  the same with ios-slim's parts: nothing should fail
#   ios-slim, here       killed on the tests' own simulator: that has to fail
# BEFORE=command runs first and AFTER=command at the end: for borrowing simulators from another queue.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd); slim=$here/../bin/ios-slim; class=ControlsUITests/${ONLY:-SwiftUIControlsUITests}
out=$(mkdir -p "$here/results" && mktemp -d "$here/results/crashes-$(date +%Y%m%d-%H%M%S).XXXXXX")
cd "$here/../examples/Controls" || exit 1
export IOS_SLIM_HOME; IOS_SLIM_HOME=$(mktemp -d); echo '{"lanes": 1, "free": 0, "off": 0}' > "$IOS_SLIM_HOME/config.json"
[ -z "${BEFORE:-}" ] || $BEFORE
ours() { xcrun simctl list devices | sed -n 's/^ *ios-slim [0-9]* (\([0-9A-F-]*\)).*/\1/p'; }
before=$(ours); other=
leave() {
  local one
  for one in $other $(ours); do
    [[ $before == *$one* ]] || { xcrun simctl shutdown "$one" 2>/dev/null; xcrun simctl delete "$one"; }
  done
  rm -rf "$IOS_SLIM_HOME"
  [ -z "${AFTER:-}" ] || $AFTER
}
trap leave EXIT; trap 'exit 130' INT TERM

"$slim" test "$class" > "$out/warm-up.txt" 2>&1 || { tail -5 "$out/warm-up.txt"; exit 1; }
mine=$("$slim" run -- /bin/sh -c 'echo "$SIM_UDID"' | tail -1)
app=$(find .ios-slim/build -name Controls.app -path '*iphonesimulator*' | head -1)
id=$(plutil -extract CFBundleIdentifier raw "$app/Info.plist")
read -r type runtime < <(xcrun simctl list devices -j | /usr/bin/python3 -c 'import json, sys
for runtime, some in json.load(sys.stdin)["devices"].items():
    for one in some:
        if one["udid"] == sys.argv[1]: print(one["deviceTypeIdentifier"], runtime)' "$mine")
other=$(xcrun simctl create "other crash" "$type" "$runtime") || exit 1
xcrun simctl bootstatus "$other" -b > /dev/null; xcrun simctl install "$other" "$app"

running() { pgrep -f "Devices/$1/.*/Controls.app/Controls" | head -1; }
one() {   # its name, the simulator where the app is killed, options
  local name=$1 where=$2 log="$out/${1//[ ,]/-}.txt" killed=0 test pid; shift 2
  "$slim" test "$class" "$@" > "$log" 2>&1 &
  test=$!
  while kill -0 $test 2>/dev/null && ((killed < 3)); do
    sleep 4
    [ -n "$(running "$mine")" ] || continue
    [ "$where" = "$mine" ] || { xcrun simctl launch "$other" "$id" > /dev/null; sleep 1; }
    pid=$(running "$where"); [ -z "$pid" ] || { kill -ABRT "$pid" && killed=$((killed + 1)); }
  done
  wait $test
  cp -R "$(ls -td .ios-slim/runs/* | head -1)" "$out/${name//[ ,]/-}"
  printf '%-20s  killed %s times  %s blamed on "Critical process"  %s\n' "$name" $killed \
    "$(grep -rhoE "[A-Za-z]+\.swift:[0-9]+.*Critical process .* crashed" "$out/${name//[ ,]/-}" | sort -u | grep -c .)" \
    "$(grep -E '^[0-9]+ passed, ' "$log" | tail -1)" | tee -a "$out/runs.txt"
}
one "stock, elsewhere" "$other" --without all
one "ios-slim, elsewhere" "$other"
one "ios-slim, here" "$mine"
echo "Logs: $out"
