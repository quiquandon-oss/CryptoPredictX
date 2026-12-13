#!/usr/bin/env bash
# End-to-end backup test on a local, disposable PostgreSQL. Used by CI.
# Creates a throw-away age key. Never use this key for real backups.
# Environment: PGHOST, PGPORT, PGUSER (and PGPASSWORD if needed) for a local server.
set -euo pipefail
set +x
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

src="cpx_src_$$"; dst="cpx_restore_$$"
createdb "$src"; createdb "$dst"
for f in "$root"/supabase/migrations/*.sql; do
  psql -X -q -v ON_ERROR_STOP=1 -d "$src" -f "$f"
done
psql -X -q -v ON_ERROR_STOP=1 -d "$src" -f "$root/tests/fixtures/seed.sql"

age-keygen -o "$work/test-identity.txt" 2>/dev/null
recipient="$(age-keygen -y "$work/test-identity.txt")"

# Commit a source row after the exported snapshot is fixed but before pg_dump
# reads it. The restored database and manifest must both exclude this row.
snapshot_ready="$work/snapshot-ready"
(
  for _ in $(seq 1 200); do
    [[ -e "$snapshot_ready" ]] && break
    sleep 0.05
  done
  [[ -e "$snapshot_ready" ]] || { echo "FAIL: backup did not export a snapshot" >&2; exit 30; }
  psql -X -q -v ON_ERROR_STOP=1 -d "$src" -c \
    "insert into cpx.system_events (kind, detail) values ('backup_snapshot_concurrency_test', '{}')"
) &
writer_pid=$!

BACKUP_TEST_SNAPSHOT_READY_FILE="$snapshot_ready" BACKUP_TEST_DELAY_SECONDS=2 \
  CPX_DATABASE_URL="postgresql:///$src" AGE_RECIPIENT="$recipient" OUT_DIR="$work/out" \
  bash "$here/backup.sh"
wait "$writer_pid"

dump="$(ls "$work"/out/*.dump.age)"
manifest="$(ls "$work"/out/*.manifest.json)"

# Negative test: a wrong key must fail.
age-keygen -o "$work/wrong.txt" 2>/dev/null
if age --decrypt --identity "$work/wrong.txt" "$dump" >/dev/null 2>&1; then
  echo "FAIL: wrong key decrypted the backup" >&2; exit 20
fi
echo "PASS: wrong key rejected"

# Negative test: a corrupted copy must fail the checksum.
cp "$dump" "$work/corrupt.dump.age"; printf 'x' >> "$work/corrupt.dump.age"
if TARGET_DATABASE_URL="postgresql:///$dst" bash "$here/restore-test.sh" \
     "$work/corrupt.dump.age" "$manifest" "$work/test-identity.txt" 2>/dev/null; then
  echo "FAIL: corrupted backup accepted" >&2; exit 21
fi
echo "PASS: corrupted backup rejected"

TARGET_DATABASE_URL="postgresql:///$dst" bash "$here/restore-test.sh" \
  "$dump" "$manifest" "$work/test-identity.txt"

source_concurrent_rows="$(psql -X -A -t -d "$src" -c \
  "select count(*) from cpx.system_events where kind = 'backup_snapshot_concurrency_test'")"
restored_concurrent_rows="$(psql -X -A -t -d "$dst" -c \
  "select count(*) from cpx.system_events where kind = 'backup_snapshot_concurrency_test'")"
[[ "$source_concurrent_rows" = "1" && "$restored_concurrent_rows" = "0" ]] || {
  echo "FAIL: backup snapshot was not consistent (source=$source_concurrent_rows restored=$restored_concurrent_rows)" >&2
  exit 22
}
echo "PASS: manifest counts and dump share one snapshot during concurrent writes"

# The restored copy must still enforce the security tests.
psql -X -A -t -v ON_ERROR_STOP=1 -d "$dst" -f "$root/tests/sql/test_security.sql" 2>/dev/null | grep -q "ALL SECURITY TESTS PASSED"
echo "PASS: security tests on the restored copy"
bash "$here/test-gitlab-package-transfer.sh"
jq -c '{size_bytes, schema_version: .database.schema_version}' "$manifest"
dropdb "$src"; dropdb "$dst"
echo "local-roundtrip: PASS"
