#!/bin/bash
# Usage: bench/crashes.sh
# Does a crash on one simulator fail the tests on another? Two simulators, the same app on both: examples/Controls runs 13 of its tests
# on one, and the app is killed as a crash would (SIGABRT). It has to happen while a test launches its own app, so on the other simulator
# it is killed every 2 to 3 s for the whole run. About 12 minutes.
#   stock, elsewhere     killed on the other simulator, ios-slim test --without all: how Xcode behaves
#   ios-slim, elsewhere  the same with ios-slim's parts, and a launch for every test: nothing should fail
#   ios-slim, here       killed three times on the tests' own simulator: that has to fail
#   ios-slim, launching  the same, as soon as its process is there: that too (XCTest hangs then, with or without ios-slim)
# BEFORE=command runs first and AFTER=command at the end: for borrowing simulators from another queue.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd); slim=$here/../bin/ios-slim; class=ControlsUITests/${ONLY:-SwiftUIControlsUITests}
out=$(mkdir -p "$here/results" && mktemp -d "$here/results/crashes-$(date +%Y%m%d-%H%M%S).XXXXXX")
cd "$here/../examples/Controls" || exit 1
export IOS_SLIM_HOME; IOS_SLIM_HOME=$(mktemp -d); echo '{"lanes": 1, "free": 0, "off": 0}' > "$IOS_SLIM_HOME/config.json"
[ -z "${BEFORE:-}" ] || $BEFORE
ours() { xcrun simctl list devices | sed -n 's/^ *ios-slim [0-9]* (\([0-9A-F-]*\)).*/\1/p'; }
before=$(ours); other=; mine=
leave() {
  local one
  for one in $other $(ours); do
    [[ $before == *$one* ]] || { xcrun simctl shutdown "$one" 2>/dev/null; xcrun simctl delete "$one"; }
  done
  for one in ~/Library/Logs/DiagnosticReports{,/Retired}/Controls-*.ips; do
    [ ! -e "$one" ] || [ -z "$other" ] || ! grep -qE "Devices.{1,3}($other|$mine)" "$one" || rm "$one"
  done
  rm -rf "$IOS_SLIM_HOME"
  [ -z "${AFTER:-}" ] || $AFTER
}
trap leave EXIT; trap 'exit 130' INT TERM

"$slim" test "$class" > "$out/warm-up.txt" 2>&1   # it only has to build
mine=$("$slim" run -- /bin/sh -c 'echo "$SIM_UDID"' | tail -1)
app=$(find .ios-slim/build -name Controls.app -path '*iphonesimulator*' | head -1)
[ -n "$app" ] || { tail -5 "$out/warm-up.txt"; exit 1; }
id=$(plutil -extract CFBundleIdentifier raw "$app/Info.plist")
read -r type runtime < <(xcrun simctl list devices -j | /usr/bin/python3 -c 'import json, sys
for runtime, some in json.load(sys.stdin)["devices"].items():
    for one in some:
        if one["udid"] == sys.argv[1]: print(one["deviceTypeIdentifier"], runtime)' "$mine")
other=$(xcrun simctl create "other crash" "$type" "$runtime") || exit 1
xcrun simctl bootstatus "$other" -b > /dev/null; xcrun simctl install "$other" "$app"

running() { pgrep -f "Devices/$1/.*/Controls.app/Controls" | head -1; }
one() {   # its name, the simulator where the app is killed, how often at most, options
  local name=$1 where=$2 most=$3 to="$out/${1//[ ,]/-}" killed=0 test pid last=; shift 3
  "$slim" test "$class" "$@" > "$to.txt" 2>&1 &
  test=$!
  while kill -0 $test 2>/dev/null && [ -z "$(running "$mine")" ]; do sleep 0.5; done
  while kill -0 $test 2>/dev/null; do
    if ((killed >= most)); then sleep 1; continue; fi
    if [[ $name == *launching ]]; then
      pid=$(running "$mine"); if [ -z "$pid" ] || [ "$pid" = "$last" ]; then sleep 0.05; continue; fi; last=$pid
    elif [ "$where" = "$mine" ]; then sleep 4; else xcrun simctl launch "$other" "$id" > /dev/null; sleep 1; fi
    pid=$(running "$where")
    [ -z "$pid" ] || { kill -ABRT "$pid" && killed=$((killed + 1)) && date +%T >> "$to.killed"; }
  done
  wait $test
  cp -R "$(ls -td .ios-slim/runs/* | head -1)" "$to"
  printf '%-20s  killed %s times  "Critical process" %s times  ignored %s times  %s\n' "$name" $killed \
    "$(cat "$to"/lane-*.log | grep -c 'error: .*Critical process')" "$(cat "$to"/lane-*.log | grep -c 'crashed on another simulator')" \
    "$(grep -E '^[0-9]+ passed, ' "$to.txt" | tail -1)" | tee -a "$out/runs.txt"
}
one "stock, elsewhere" "$other" 999 --without all
one "ios-slim, elsewhere" "$other" 999 --without session
one "ios-slim, here" "$mine" 3
one "ios-slim, launching" "$mine" 3 --without session
echo "Logs: $out"
