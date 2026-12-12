#!/bin/bash
# C2 full matrix driver. Writes one JSON line per run to results.jsonl.
cd "$(dirname "$0")"; . .venv/bin/activate
export HF_HOME=$PWD/hf HF_HUB_OFFLINE=1 TFM3_PATH=$PWD/hf/hub/models--google--timesfm-3.0-pytorch/snapshots/297aa8f81ab7e152fa70c00de64e2da596d50572
: > results.jsonl
for n in 1 5 15; do for m in chronos3 tfm25 tfm3 chronos3+tfm25 chronos3+tfm3; do
  if sync && echo 3 > /proc/sys/vm/drop_caches 2>/dev/null; then cache=dropped; else cache=not_dropped; fi
  start=$(date -u +%FT%TZ)
  line=$(timeout 1500 python run_model.py "$m" "$n" 5 2>>stderr.log | tail -1); rc=$?
  echo "{\"started\":\"$start\",\"page_cache\":\"$cache\",\"rc\":$rc,\"result\":${line:-null}}" >> results.jsonl
done; done
echo DONE
