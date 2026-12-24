#!/bin/bash
# Follow a list of accounts one after another, with no agent in the loop (no tokens).
#   scripts/browser/follow-queue.sh <platform> <queue file> [day] [extra capture.mjs follow flags...]
# The queue has one account per line: `handle|anything else` (X, Instagram: a handle; Reddit: a
# subreddit name; Substack: a writer's handle). Lines starting with # are skipped.
# Each result is one JSON line in <queue file>.results.jsonl. Stops at once on exit 3 (cap reached
# or the site refused a follow) or 2 (signed out). Pacing is capture.mjs's own (~30 s a follow).
set -u
plat=$1; queue=$2; day=${3:-$(date -u +%F)}; shift 3 2>/dev/null || shift $#
cd "$(dirname "$0")/../.." || exit 1
out="$queue.results.jsonl"
case $plat in
  x) url() { echo "https://x.com/$1"; } ;;
  instagram) url() { echo "https://www.instagram.com/$1/"; } ;;
  reddit) url() { echo "https://www.reddit.com/r/$1/"; } ;;
  substack) url() { echo "https://substack.com/@$1"; } ;;
  *) echo "platform: x, instagram, reddit or substack" >&2; exit 1 ;;
esac
n=0
while IFS='|' read -r handle _; do
  handle=$(echo "$handle" | tr -d '@ \r')
  [ -z "$handle" ] || [ "${handle:0:1}" = "#" ] && continue
  n=$((n + 1))
  res=$(node scripts/browser/capture.mjs follow "$plat" "$(url "$handle")" --day "$day" "$@" 2>&1); code=$?
  line=$(printf '%s\n' "$res" | tail -1)
  echo "$line" >> "$out"
  echo "$n $handle: $line"
  case $code in
    3) echo "stopped: cap reached or the site refused a follow" >&2; exit 3 ;;
    2) echo "stopped: signed out" >&2; exit 2 ;;
    75) echo "busy: $handle skipped" >&2 ;;
  esac
done < "$queue"
echo "done: $n accounts"
