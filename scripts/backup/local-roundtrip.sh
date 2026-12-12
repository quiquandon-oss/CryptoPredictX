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

CPX_DATABASE_URL="postgresql:///$src" AGE_RECIPIENT="$recipient" OUT_DIR="$work/out" \
  bash "$here/backup.sh"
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

# The restored copy must still enforce the security tests.
psql -X -A -t -v ON_ERROR_STOP=1 -d "$dst" -f "$root/tests/sql/test_security.sql" 2>/dev/null | grep -q "ALL SECURITY TESTS PASSED"
echo "PASS: security tests on the restored copy"
jq -c '{size_bytes, schema_version: .database.schema_version}' "$manifest"
dropdb "$src"; dropdb "$dst"
echo "local-roundtrip: PASS"
