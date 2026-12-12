#!/bin/bash
# Shared by drive.sh and test_drive.sh. Source only.
# "rc" is the exit status of timeout/the command, never of a pipeline stage.
# ok=true only when rc == 0 AND the last stdout line is a JSON object;
# otherwise ok=false and result=null.

# run_one <started> <page_cache> <command...>  -> prints one JSON line
run_one() {
  local start=$1 cache=$2; shift 2
  local out rc line ok
  out=$(mktemp)
  timeout "${BENCH_TIMEOUT:-1500}" "$@" >"$out" 2>>"${BENCH_STDERR:-stderr.log}"
  rc=$?
  line=$(tail -n 1 "$out")
  rm -f "$out"
  ok=false
  if [ "$rc" -eq 0 ] && printf '%s' "$line" | python3 -I -c 'import json,sys; d=json.loads(sys.stdin.read()); sys.exit(0 if isinstance(d, dict) else 1)' 2>/dev/null; then
    ok=true
  else
    line=null
  fi
  printf '{"started":"%s","page_cache":"%s","rc":%d,"ok":%s,"result":%s}\n' "$start" "$cache" "$rc" "$ok" "$line"
}
