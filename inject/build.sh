#!/bin/bash
# build.sh <folder>: libios-slim-app.dylib and libios-slim-runner.dylib. `ios-slim test` calls it when they are missing for this
# Xcode or their sources have changed, and loads them through the test run's .xctestrun file.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); out=${1:?usage: build.sh <folder>}; mkdir -p "$out"
sdk=$(xcrun -sdk iphonesimulator --show-sdk-path); platform=$(xcrun -sdk iphonesimulator --show-sdk-platform-path)
target=arm64-apple-ios17.0-simulator
c() { xcrun -sdk iphonesimulator clang -c -O2 -Wall -fobjc-arc -target "$target" -isysroot "$sdk" "$1" -o "$2"; }
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
c "$here/speed/conformances.c" "$work/conformances.o" & c "$here/speed/quiet.m" "$work/quiet.o" & c "$here/speed/looks.m" "$work/looks.o" &
c "$here/app/start.c" "$work/app.o" & c "$here/runner/start.c" "$work/runner.o" &
for job in $(jobs -p); do wait "$job"; done
swift=(xcrun -sdk iphonesimulator swiftc -emit-library -O -whole-module-optimization -swift-version 5 -target "$target" -sdk "$sdk")
"${swift[@]}" -module-name SlimApp \
  "$here"/Shared.swift "$here"/app/*.swift "$work"/{app,conformances,quiet,looks}.o -o "$out/libios-slim-app.dylib" &
app=$!
xctest=(-F "$platform/Developer/Library/Frameworks" -I "$platform/Developer/usr/lib" -L "$platform/Developer/usr/lib")
"${swift[@]}" -module-name SlimRunner "${xctest[@]}" \
  "$here"/Shared.swift "$here"/runner/*.swift "$work/runner.o" -o "$out/libios-slim-runner.dylib"
wait "$app"
codesign -f -s - "$out"/libios-slim-*.dylib 2>/dev/null
