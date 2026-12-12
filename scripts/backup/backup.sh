#!/usr/bin/env bash
# Encrypted logical backup of schema cpx.
#
# Inputs (environment):
#   CPX_DATABASE_URL  PostgreSQL URL with TLS (sslmode=require for Supabase). Secret. Never printed.
#   AGE_RECIPIENT     age public key (age1...). Not secret. The private identity stays offline.
#   OUT_DIR           output directory (default: ./backup-out)
#   GIT_SHA           commit that produced the backup (default: CI_COMMIT_SHA or "unknown")
#
# Output: cpx-<UTC>.dump.age and cpx-<UTC>.manifest.json in OUT_DIR.
# The manifest has no secrets: timestamp, schema version, row counts, size, SHA-256.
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

# Row counts and schema version, as one JSON object, read before the dump.
# The dump runs in its own snapshot, so counts can differ if writers are active.
# Stop writers (or use the pre-migration window) for an exact match.
counts_json="$(psql --dbname="$CPX_DATABASE_URL" -X -A -t -v ON_ERROR_STOP=1 <<'SQL'
select json_build_object(
  'schema_version', (select max(version) from cpx.schema_version),
  'row_counts', (select json_object_agg(t.relname, (xpath('/row/c/text()',
       query_to_xml(format('select count(*) as c from cpx.%I', t.relname), false, true, '')))[1]::text::bigint
       order by t.relname)
     from pg_class t join pg_namespace n on n.oid = t.relnamespace
    where n.nspname = 'cpx' and t.relkind = 'r'))
SQL
)"

# Custom format, schema cpx only, no ownership. Encrypt in the pipe: no plaintext on disk.
pg_dump --dbname="$CPX_DATABASE_URL" --format=custom --schema=cpx --no-owner --compress=6 \
  | age --encrypt --recipient "$AGE_RECIPIENT" --output "$dump"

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
