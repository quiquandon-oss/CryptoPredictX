#!/usr/bin/env bash
# C3 secret scan r4. Run in the folder that holds <repo>.git mirror clones, tools/ and the gitleaks binary.
# Usage: tools/run_scan.sh ./gitleaks CryptoPulseV2 PulseWorkerV2
# Output: run/<repo>/ (raw reports, local only) and run/summary.tsv (pass, repo, exit codes, counts).
set -euo pipefail
GL=$1; shift
mkdir -p run; : > run/summary.tsv
strip() { sed 's/\x1b\[[0-9;]*m//g'; }
for R in "$@"; do
  O=run/$R; mkdir -p "$O"
  git -C "$R.git" for-each-ref --format='%(objectname) %(refname)' > "$O/refs.txt"
  git -C "$R.git" rev-list --all --parents | awk '{print $1" "(NF>2?"M":"-")}' | sort > "$O/commits.txt"
  # Pass A: non-merge commit diffs
  set +e
  "$GL" git "$R.git" --log-opts="--all" --redact --no-banner --report-format json --report-path "$O/passA.json" 2>&1 | strip > "$O/passA.log"
  echo -e "A\t$R\tgitleaks=${PIPESTATUS[0]}" >> run/summary.tsv
  # Pass B: merge resolution diffs (combined diff) through stdin
  git -C "$R.git" log --all --merges --cc -p --format='commit %H' > "$O/merges.patch"; gs=$?
  "$GL" stdin --redact --no-banner --report-format json --report-path "$O/passB.json" < "$O/merges.patch" 2>&1 | strip > "$O/passB.log"
  echo -e "B\t$R\tgit_log=$gs\tgitleaks=${PIPESTATUS[0]}" >> run/summary.tsv
  set -e
  # Pass D: every unique binary blob reachable from all refs; raw bytes, and gzip/tar content decompressed
  mkdir -p "$O/raw" "$O/decomp"
  python3 -I tools/binblobs.py "$R.git" > "$O/binblobs.tsv"
  cut -f1 "$O/binblobs.tsv" | while read -r o; do git -C "$R.git" cat-file blob "$o" > "$O/raw/$o"; done
  for f in "$O"/raw/*; do
    [ -e "$f" ] || continue
    if file -b "$f" | grep -q '^gzip'; then o=$(basename "$f"); gunzip -c "$f" > "$O/decomp/$o"
      if file -b "$O/decomp/$o" | grep -q 'tar archive'; then mkdir -p "$O/decomp/$o.tar.d"
        tar -xf "$O/decomp/$o" -C "$O/decomp/$o.tar.d" --no-same-owner --no-same-permissions; fi
    fi
  done
  set +e
  for P in raw decomp; do
    "$GL" dir "$O/$P" --redact --no-banner --log-level trace --report-format json --report-path "$O/passD-$P.json" 2>&1 | strip > "$O/passD-$P.trace.log"
    rc=${PIPESTATUS[0]}
    files=$(find "$O/$P" -type f | wc -l); scanned=$(grep -c 'TRC Scanning path' "$O/passD-$P.trace.log")
    echo -e "D-$P\t$R\tgitleaks=$rc\tfiles=$files\tscanned_paths=$scanned" >> run/summary.tsv
  done
  set -e
done
cat run/summary.tsv
