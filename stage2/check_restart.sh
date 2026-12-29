#!/bin/bash
# Kill the filter many times with kill -9 on a real part of the history file. The outputs must have the same bytes.
# Usage: stage2/check_restart.sh data/history/mini.osm.pbf
set -eu
src=$(realpath "$1") tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
(cd "$(dirname "$0")/history" && go build -o "$tmp/history" .)
# exec, so that the process id is the program and not a shell around it
run() { exec "$tmp/history" filter -src "$src" -dir "$1" -box=-118.67,33.70,-118.15,34.34 -margin 2 -save 20ms; }
(run "$tmp/whole") >/dev/null
kills=0
for i in $(seq 200); do
  run "$tmp/parts" >/dev/null & p=$!
  sleep 0.$((RANDOM % 4 + 2))
  if kill -9 $p 2>/dev/null; then kills=$((kills + 1)); fi
  wait $p 2>/dev/null || true
  if grep -q '"Done":true' "$tmp/parts/state.json" 2>/dev/null; then break; fi
done
for f in nodes tagged ways index; do cmp "$tmp/whole/$f.bin" "$tmp/parts/$f.bin"; done
echo "same bytes after $kills kills"
