#!/bin/bash
# Tests for the C2 driver.
#  - run_one: a failed benchmark must never be recorded as ok (7 cases).
#  - drive.sh: it must never overwrite an existing output file (2 cases).
set -u
cd "$(dirname "$0")" || exit 1
# shellcheck source=run_one.sh
. ./run_one.sh
export BENCH_STDERR=/dev/null
pass=0; failn=0
check() { # name, record, expected rc, expected ok
  local rc ok res
  rc=$(printf '%s' "$2" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["rc"])')
  ok=$(printf '%s' "$2" | python3 -I -c 'import json,sys; print(str(json.load(sys.stdin)["ok"]).lower())')
  res=$(printf '%s' "$2" | python3 -I -c 'import json,sys; print("null" if json.load(sys.stdin)["result"] is None else "set")')
  if [ "$rc" = "$3" ] && [ "$ok" = "$4" ] && { [ "$4" = true ] || [ "$res" = null ]; }; then
    echo "PASS $1 (rc=$rc ok=$ok result=$res)"; pass=$((pass+1))
  else
    echo "FAIL $1 (rc=$rc ok=$ok result=$res; want rc=$3 ok=$4)"; failn=$((failn+1))
  fi
}
check "success"              "$(run_one t c python3 -I -c 'print("{\"a\": 1}")')" 0 true
check "valid JSON then exit 3" "$(run_one t c python3 -I -c 'print("{\"a\": 1}"); raise SystemExit(3)')" 3 false
check "crash, no output"     "$(run_one t c python3 -I -c 'raise RuntimeError("boom")')" 1 false
check "rc 0, not JSON"       "$(run_one t c python3 -I -c 'print("Loading weights")')" 0 false
check "rc 0, empty stdout"   "$(run_one t c true)" 0 false
check "timeout"              "$(BENCH_TIMEOUT=1 run_one t c sleep 5)" 124 false
check "killed (SIGKILL)"     "$(run_one t c bash -c 'kill -9 $$')" 137 false

# no_overwrite <name> <file> <default|explicit>: drive.sh must exit 2 and
# leave <file> unchanged. "default" runs drive.sh without BENCH_RESULTS.
no_overwrite() {
  local before after rc
  before=$(sha256sum "$2" | cut -d' ' -f1)
  if [ "$3" = default ]; then
    env -u BENCH_RESULTS bash ./drive.sh >/dev/null 2>&1
  else
    BENCH_RESULTS=$2 bash ./drive.sh >/dev/null 2>&1
  fi
  rc=$?
  after=$(sha256sum "$2" | cut -d' ' -f1)
  if [ "$rc" -eq 2 ] && [ "$before" = "$after" ]; then
    echo "PASS $1 (rc=$rc file unchanged)"; pass=$((pass+1))
  else
    echo "FAIL $1 (rc=$rc before=$before after=$after; want rc=2 and same hash)"; failn=$((failn+1))
  fi
}
tmp=$(mktemp -d)
printf 'SENTINEL - must not change\n' > "$tmp/sentinel.jsonl"
no_overwrite "refuse existing sentinel output" "$tmp/sentinel.jsonl" explicit
rm -rf "$tmp"
# Default path: the phase 1 evidence.
if [ -f results.jsonl ]; then
  no_overwrite "refuse default phase 1 results.jsonl" results.jsonl default
else
  echo "FAIL refuse default phase 1 results.jsonl (results.jsonl not found)"; failn=$((failn+1))
fi

echo "passed=$pass failed=$failn"
[ "$failn" -eq 0 ]
