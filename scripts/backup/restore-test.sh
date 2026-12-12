#!/usr/bin/env bash
# Restore a backup into a fresh, disposable database and verify it.
# Never point TARGET_DATABASE_URL at the source database.
#
# Usage: restore-test.sh <file.dump.age> <file.manifest.json> <age-identity-file>
# Environment: TARGET_DATABASE_URL  empty database on a cluster where the
#              roles anon, authenticated, cpx_reader and cpx_writer exist.
set -euo pipefail
set +x

dump="${1:?dump file}"
manifest="${2:?manifest file}"
identity="${3:?age identity file}"
: "${TARGET_DATABASE_URL:?TARGET_DATABASE_URL is required}"

for bin in pg_restore psql age sha256sum jq; do
  command -v "$bin" >/dev/null || { echo "missing tool: $bin" >&2; exit 3; }
done

start="$(date +%s)"

# 1. Integrity: SHA-256 must match the manifest.
want="$(jq -r .sha256 "$manifest")"
got="$(sha256sum "$dump" | cut -d' ' -f1)"
[ "$want" = "$got" ] || { echo "FAIL: sha256 mismatch" >&2; exit 10; }
echo "PASS: sha256"

# 2. Target must be empty: refuse to overwrite anything.
existing="$(psql --dbname="$TARGET_DATABASE_URL" -X -A -t -c \
  "select count(*) from pg_namespace where nspname = 'cpx'")"
[ "$existing" = "0" ] || { echo "FAIL: target already has schema cpx" >&2; exit 11; }

# 3. Decrypt in the pipe and restore.
age --decrypt --identity "$identity" "$dump" \
  | pg_restore --dbname="$TARGET_DATABASE_URL" --no-owner --exit-on-error
echo "PASS: restore"

# 4. Row counts must match the manifest.
jq -r '.database.row_counts | to_entries[] | "\(.key) \(.value)"' "$manifest" |
while read -r table want_rows; do
  got_rows="$(psql --dbname="$TARGET_DATABASE_URL" -X -A -t -v ON_ERROR_STOP=1 \
    -c "select count(*) from cpx.\"${table}\"")"
  [ "$got_rows" = "$want_rows" ] || { echo "FAIL: $table rows $got_rows != $want_rows" >&2; exit 12; }
done
echo "PASS: row counts"

# 5. Controls survive the restore: ledger triggers and RLS.
triggers="$(psql --dbname="$TARGET_DATABASE_URL" -X -A -t -c \
  "select count(*) from pg_trigger t join pg_class c on c.oid = t.tgrelid
     join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'cpx' and t.tgname in
      ('predictions_immutable','predictions_no_truncate','outcomes_immutable','outcomes_no_truncate')")"
[ "$triggers" = "4" ] || { echo "FAIL: ledger triggers missing ($triggers/4)" >&2; exit 13; }
no_rls="$(psql --dbname="$TARGET_DATABASE_URL" -X -A -t -c \
  "select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'cpx' and c.relkind = 'r' and not c.relrowsecurity")"
[ "$no_rls" = "0" ] || { echo "FAIL: $no_rls tables without RLS" >&2; exit 14; }
echo "PASS: ledger triggers and RLS"

# 6. Schema version must match.
want_v="$(jq -r .database.schema_version "$manifest")"
got_v="$(psql --dbname="$TARGET_DATABASE_URL" -X -A -t -c "select max(version) from cpx.schema_version")"
[ "$want_v" = "$got_v" ] || { echo "FAIL: schema version $got_v != $want_v" >&2; exit 15; }
echo "PASS: schema version $got_v"

echo "restore-test: PASS in $(( $(date +%s) - start )) s"
