#!/bin/bash
# Usage: bench/bugs.sh [--dry] [NAME...]
# Does ios-slim find the same bugs as Xcode? Each patch in bench/bugs plants a bug in a copy of the Demo, or something odd but good that
# no test should mind. Then all UI tests run on one simulator, and the names of the failed ones are compared:
#   Xcode     ios-slim test --without all
#   ios-slim  ios-slim test --animations off
# Prints the table for docs/evidence.md; its seconds are the sum of the tests' own. "Not as planted" means that neither run has the failures
# that the patch's first line expects, so the row proves nothing until you know why.
# About 4 minutes a patch; NAME picks some, such as crash. Exit code 1 if any two differ. --dry only applies each patch and takes it back.
set -uo pipefail
dry=; if [[ ${1:-} == --dry ]]; then dry=1; shift; fi
if [[ ${1:-} == -* ]]; then sed -n '2,/^[^#]/ { /^#/s/^# \{0,1\}//p; }' "$0"; exit 2; fi
here=$(cd "$(dirname "$0")" && pwd); names=("$@"); same=0
if (($# == 0)); then for patch in "$here"/bugs/*.patch; do names+=("$(basename "$patch" .patch)"); done; fi
copy=$(mktemp -d) || exit 1
trap 'rm -rf "$copy"' EXIT; trap 'exit 130' INT TERM
mkdir -p "$copy/examples/Demo"; cp -R "$here/../kit" "$copy"
cp -R "$here/../examples/Demo/"{App,UITests,UnitTests,Demo.xcodeproj} "$copy/examples/Demo"; cp -R "$copy/examples/Demo" "$copy/clean"
cd "$copy/examples/Demo" || exit 1

run() {   # its name in $out, and the options
  "$here/../bin/ios-slim" test DemoUITests --lanes 1 "${@:2}" > "$out/$1.txt" 2>&1; local code=$?
  cp -R "$(sed -n 's/^run: \([^ ]*\) .*/\1/p' "$out/$1.txt")" "$out/$1"
  return $code
}
compare() {   # a patch's name: prints its line, and fails if the two runs differ
  /usr/bin/python3 - "$1" "$here/bugs/$1.patch" "$out/$1-xcode/result.json" "$out/$1-ios-slim/result.json" << 'END'
import json, re, sys
name, patch, *paths = sys.argv[1:]
try:
    runs = [json.load(open(path)) for path in paths]
except OSError as error:
    print(f"| {name} | no result: {error.filename} | | | | DIFFERENT |")
    sys.exit(1)
planted, every = re.findall(r"\w+/test\w+", open(patch).readline()), sorted({test for run in runs for test in run["tests"]})
failed = [[test.split("/", 1)[1] for test in every if run["tests"].get(test, {}).get("state") != "passed"] + run["problems"]
          for run in runs]
right = [who for who, names in zip(("Xcode", "ios-slim"), failed) if names == planted]
same = failed[0] == failed[1]
verdict = ("same" if same else "DIFFERENT") + (", not as planted" if not right else "" if same else f", {right[0]} is right")
verdict += ", and ios-slim names a lost tap" * bool(runs[1]["lost"])
seconds = [f"{sum(test['seconds'] for test in run['tests'].values()):.0f} s" for run in runs]
print("|", " | ".join([name, *(", ".join(names) or "nothing" for names in failed), *seconds, verdict]), "|")
sys.exit(not same)
END
}
apply() { git -C "$copy" apply "$@" "$here/bugs/$name.patch"; }
clean() { diff -r "$copy/clean/App" App > /dev/null && diff -r "$copy/clean/UITests" UITests > /dev/null; }

if [ -z "$dry" ]; then
  out=$(mkdir -p "$here/results" && mktemp -d "$here/results/bugs-$(date +%Y%m%d-%H%M%S).XXXXXX"); echo "Logs: $out"
  { sw_vers; xcodebuild -version; sysctl -n machdep.cpu.brand_string hw.memsize; } > "$out/mac.txt"
  run no-bug --animations off || { echo "The Demo fails without any bug. Repair that first: $out/no-bug.txt"; exit 1; }
  printf '%s\n' "| Bug | Failed with Xcode's timing | Failed with ios-slim | Xcode | ios-slim | |" "|---|---|---|---|---|---|"
fi
for name in "${names[@]}"; do
  if ! apply || clean; then echo "$name can't be planted. There are: $(cd "$here/bugs" && echo *.patch)"; exit 1; fi
  if [ -n "$dry" ]; then echo "$name: applies"; same=$((same + 1))
  else
    "$here/../bin/ios-slim" test --build > "$out/$name-build.txt" 2>&1 &&
      { run "$name-xcode" --without all; run "$name-ios-slim" --animations off; }
    if compare "$name" | tee -a "$out/result.txt"; then same=$((same + 1)); fi
  fi
  if ! apply -R || ! clean; then echo "$name can't be taken back"; exit 1; fi
done
echo "$same of ${#names[@]} $(if [ -n "$dry" ]; then echo "can be planted"; else echo "the same"; fi)"
((same == ${#names[@]}))
