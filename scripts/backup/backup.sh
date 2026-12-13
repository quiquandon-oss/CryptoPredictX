#!/usr/bin/env bash
# Encrypted logical backup of schema cpx from one exported PostgreSQL snapshot.
#
# Inputs (environment):
#   CPX_DATABASE_URL  PostgreSQL URL with TLS (sslmode=require for Supabase). Secret. Never printed.
#   AGE_RECIPIENT     age public key (age1...). Not secret. The private identity stays offline.
#   OUT_DIR           output directory (default: ./backup-out)
#   GIT_SHA           commit that produced the backup (default: CI_COMMIT_SHA or "unknown")
#
# Output: cpx-<UTC>.dump.age and cpx-<UTC>.manifest.json in OUT_DIR.
# The manifest has no secrets: timestamp, git SHA, schema version, snapshot row counts, size, SHA-256.
set -euo pipefail
set +x

: "${CPX_DATABASE_URL:?CPX_DATABASE_URL is required}"
: "${AGE_RECIPIENT:?AGE_RECIPIENT is required}"
case "$AGE_RECIPIENT" in age1*) ;; *) echo "AGE_RECIPIENT must be an age public key" >&2; exit 2 ;; esac
OUT_DIR="${OUT_DIR:-./backup-out}"
GIT_SHA="${GIT_SHA:-${CI_COMMIT_SHA:-unknown}}"

for bin in pg_dump psql age sha256sum; do
  command -v "$bin" >/dev/null || { echo "missing tool: $bin" >&2; exit 3; }
done

umask 077
mkdir -p "$OUT_DIR"
ts="$(date -u +%Y%m%dT%H%M%SZ)"
base="cpx-${ts}"
dump="$OUT_DIR/${base}.dump.age"
manifest="$OUT_DIR/${base}.manifest.json"

# Keep one REPEATABLE READ transaction open while pg_dump imports its exported
# snapshot. The manifest counts and the archive therefore describe the same
# database state, even when writers commit while the dump is running.
coproc SNAPSHOT_SESSION {
  psql --dbname="$CPX_DATABASE_URL" -X -q -A -t -v ON_ERROR_STOP=1
}
snapshot_pid="$SNAPSHOT_SESSION_PID"
snapshot_in="${SNAPSHOT_SESSION[1]}"
snapshot_out="${SNAPSHOT_SESSION[0]}"

cleanup_snapshot() {
  if [[ -n "${snapshot_in:-}" ]]; then
    printf 'ROLLBACK;\n\\q\n' 1>&"$snapshot_in" 2>/dev/null || true
    exec {snapshot_in}>&- 2>/dev/null || true
  fi
  if [[ -n "${snapshot_out:-}" ]]; then
    exec {snapshot_out}<&- 2>/dev/null || true
  fi
  if [[ -n "${snapshot_pid:-}" ]]; then
    wait "$snapshot_pid" 2>/dev/null || true
  fi
}
trap cleanup_snapshot EXIT

printf 'BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\nSELECT pg_export_snapshot();\n' >&"$snapshot_in"
IFS= read -r snapshot <&"$snapshot_out"
[[ "$snapshot" =~ ^[0-9A-Fa-f-]+$ ]] || {
  echo "failed to export a valid PostgreSQL snapshot" >&2
  exit 4
}

printf "%s\n" "SELECT json_build_object(
  'schema_version', (SELECT max(version) FROM cpx.schema_version),
  'row_counts', (
    SELECT COALESCE(json_object_agg(t.relname, (
      xpath('/row/c/text()', query_to_xml(
        format('SELECT count(*) AS c FROM cpx.%I', t.relname), false, true, ''
      )))[1]::text::bigint ORDER BY t.relname), '{}'::json)
    FROM pg_class t
    JOIN pg_namespace n ON n.oid = t.relnamespace
    WHERE n.nspname = 'cpx' AND t.relkind = 'r'
  )
)::text;" >&"$snapshot_in"
IFS= read -r counts_json <&"$snapshot_out"
[[ "$counts_json" == \{*\} ]] || {
  echo "failed to read snapshot row counts" >&2
  exit 5
}

# Deterministic test hook. It is inactive unless the disposable CI test sets
# both variables. It lets a concurrent insert commit after snapshot export.
if [[ -n "${BACKUP_TEST_SNAPSHOT_READY_FILE:-}" ]]; then
  : > "$BACKUP_TEST_SNAPSHOT_READY_FILE"
  delay="${BACKUP_TEST_DELAY_SECONDS:-0}"
  [[ "$delay" =~ ^[0-9]+$ ]] || { echo "invalid BACKUP_TEST_DELAY_SECONDS" >&2; exit 6; }
  sleep "$delay"
fi

# pg_dump imports the same snapshot used for counts. Encryption is streamed:
# no plaintext dump is written to disk.
pg_dump --dbname="$CPX_DATABASE_URL" --snapshot="$snapshot" --format=custom \
  --schema=cpx --no-owner --compress=6 \
  | age --encrypt --recipient "$AGE_RECIPIENT" --output "$dump"

# Release the exported snapshot only after pg_dump has completed.
printf 'COMMIT;\n\\q\n' >&"$snapshot_in"
exec {snapshot_in}>&-
exec {snapshot_out}<&-
wait "$snapshot_pid"
snapshot_pid=""
snapshot_in=""
snapshot_out=""

size="$(stat -c %s "$dump")"
sha="$(sha256sum "$dump" | cut -d' ' -f1)"

cat > "$manifest" <<JSON
{
  "format": "pg_dump-custom+age",
  "file": "${base}.dump.age",
  "created_at_utc": "${ts}",
  "git_sha": "${GIT_SHA}",
  "size_bytes": ${size},
  "sha256": "${sha}",
  "database": ${counts_json}
}
JSON

echo "backup: ${base}.dump.age size=${size} sha256=${sha}"
