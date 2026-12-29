#!/bin/bash
# check.sh: in a simulator, asks conformances.c and the Swift runtime the same questions. Run it after changing anything here
# and with a new Xcode or iOS. ~40 s. Exit code 1: an answer was wrong, or the runtime doesn't use the table. 3: it could not
# check. What quiet.m or looks.m no longer finds is only printed: that part stays out by itself. Without $SIM_UDID it borrows a
# simulator from the queue.
set -euo pipefail
cd "$(dirname "$0")"
if [ -z "${SIM_UDID:-}" ]; then exec ../../bin/ios-slim run -- "$PWD/$(basename "$0")"; fi
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
target=arm64-apple-ios17.0-simulator
library=(xcrun -sdk iphonesimulator clang -O2 -fobjc-arc -target "$target" -dynamiclib -framework Foundation
  -L "$(xcrun -sdk iphonesimulator --show-sdk-path)/usr/lib/swift" -lswiftCore conformances.c quiet.m looks.m -o "$out/speed.dylib")
check=(xcrun -sdk iphonesimulator swiftc -Onone -target "$target" check.swift -o "$out/check")
run=(xcrun simctl spawn "$SIM_UDID" "$out/check")
platform=$(xcrun -sdk iphonesimulator --show-sdk-platform-path) || exit 3
{ "${library[@]}" && "${check[@]}" && "${run[@]}"; } || exit 3   # the last one: without the library, does anything run there?
code=0
SIMCTL_CHILD_DYLD_INSERT_LIBRARIES="$out/speed.dylib" "${run[@]}" "$platform/Developer" || code=$?
case $code in 0|3) exit $code;; *) exit 1;; esac   # a crash is as bad as a wrong answer
