#!/usr/bin/env bash
# Catch the two .env traps before a run wastes time on them.
set -uo pipefail
cd "$(dirname "$0")/.."
f="${1:-.env}"; bad=0
[ -f "$f" ] || { echo "no $f"; exit 0; }

while IFS= read -r line; do
  case "$line" in ''|\#*) continue;; esac
  case "$line" in *"<"*|*">"*)
    echo "FAIL  unfilled placeholder aborts sourcing: ${line%%=*}"; bad=1;; esac
  v="${line#*=}"
  case "$v" in *" #"*)
    echo "WARN  inline comment becomes part of the value: ${line%%=*}"; bad=1;; esac
done < "$f"

if ! ( set -a; . "./$f"; set +a ) 2>/dev/null; then
  echo "FAIL  $f does not source cleanly"; bad=1
fi
[ "$bad" = 0 ] && echo "OK    $f sources cleanly, no placeholders or inline comments"
exit "$bad"
