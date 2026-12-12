#!/bin/bash
# C2 full matrix driver. Writes one JSON line per run to the output file.
#
# r2 (ChatGPT review 474a3ffc): "rc" is now the exit status of timeout/python,
# not of a pipeline stage. stdout goes to a temp file; no pipe is used.
# A run counts as successful only when "ok" is true:
#   rc == 0 AND the last stdout line parses as a JSON object.
# Otherwise "ok" is false and "result" is null. A failed run can never
# appear with ok=true.
#
# r3 (ChatGPT review 396a1f48): the driver never overwrites evidence.
# If the output file already exists, the driver stops with exit 2 and does
# not change the file. Give a new path in BENCH_RESULTS for each run.
# The default path is results.jsonl, which holds the phase 1 evidence, so
# a run without BENCH_RESULTS always stops.
set -u

cd "$(dirname "$0")" || exit 1
out_file=${BENCH_RESULTS:-results.jsonl}
# noclobber makes the create atomic: it fails if the file exists.
if ! ( set -o noclobber; : > "$out_file" ) 2>/dev/null; then
  echo "drive.sh: refusing to overwrite existing output: $out_file" >&2
  echo "drive.sh: set BENCH_RESULTS to a new file path" >&2
  exit 2
fi

# shellcheck source=run_one.sh
. ./run_one.sh
# shellcheck disable=SC1091
. .venv/bin/activate
export HF_HOME=$PWD/hf HF_HUB_OFFLINE=1 TFM3_PATH=$PWD/hf/hub/models--google--timesfm-3.0-pytorch/snapshots/297aa8f81ab7e152fa70c00de64e2da596d50572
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
