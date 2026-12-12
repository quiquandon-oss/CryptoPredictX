#!/bin/bash
# C2 full matrix driver. Writes one JSON line per run to results.jsonl.
#
# r2 (ChatGPT review 474a3ffc): "rc" is now the exit status of timeout/python,
# not of a pipeline stage. stdout goes to a temp file; no pipe is used.
# A run counts as successful only when "ok" is true:
#   rc == 0 AND the last stdout line parses as a JSON object.
# Otherwise "ok" is false and "result" is null. A failed run can never
# appear with ok=true.
set -u

cd "$(dirname "$0")" || exit 1
# shellcheck source=run_one.sh
. ./run_one.sh
# shellcheck disable=SC1091
. .venv/bin/activate
export HF_HOME=$PWD/hf HF_HUB_OFFLINE=1 TFM3_PATH=$PWD/hf/hub/models--google--timesfm-3.0-pytorch/snapshots/297aa8f81ab7e152fa70c00de64e2da596d50572
out_file=${BENCH_RESULTS:-results.jsonl}
: > "$out_file"
fail=0
for n in 1 5 15; do for m in chronos3 tfm25 tfm3 chronos3+tfm25 chronos3+tfm3; do
  if sync && echo 3 > /proc/sys/vm/drop_caches 2>/dev/null; then cache=dropped; else cache=not_dropped; fi
  start=$(date -u +%FT%TZ)
  rec=$(run_one "$start" "$cache" python run_model.py "$m" "$n" 5)
  echo "$rec" >> "$out_file"
  case $rec in *'"ok":true'*) ;; *) fail=1 ;; esac
done; done
echo DONE
exit "$fail"
