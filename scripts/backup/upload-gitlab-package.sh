#!/usr/bin/env bash
# Upload an already encrypted backup to GitLab Generic Package Registry.
# This script is deliberately opt-in and does not run as part of normal CI.
set -euo pipefail
set +x

if [[ "${BACKUP_UPLOAD_ENABLED:-}" != "true" ]]; then
  echo "backup upload disabled; set BACKUP_UPLOAD_ENABLED=true to opt in" >&2
  exit 2
fi
: "${CI_API_V4_URL:?CI_API_V4_URL is required}"
: "${CI_PROJECT_ID:?CI_PROJECT_ID is required}"
: "${CI_JOB_TOKEN:?CI_JOB_TOKEN is required}"

dump="${1:?usage: upload-gitlab-package.sh DUMP.age MANIFEST.json PACKAGE_VERSION}"
manifest="${2:?usage: upload-gitlab-package.sh DUMP.age MANIFEST.json PACKAGE_VERSION}"
package_version="${3:?usage: upload-gitlab-package.sh DUMP.age MANIFEST.json PACKAGE_VERSION}"

[[ -f "$dump" && -f "$manifest" ]] || { echo "backup files not found" >&2; exit 3; }
[[ "$package_version" =~ ^[A-Za-z0-9._-]{1,128}$ ]] || { echo "invalid package version" >&2; exit 4; }
command -v curl >/dev/null || { echo "missing tool: curl" >&2; exit 5; }
command -v jq >/dev/null || { echo "missing tool: jq" >&2; exit 5; }
command -v sha256sum >/dev/null || { echo "missing tool: sha256sum" >&2; exit 5; }

file_name="$(basename "$dump")"
manifest_file_name="$(basename "$manifest")"
expected_manifest_name="cpx-$package_version.manifest.json"
expected_dump_name="cpx-$package_version.dump.age"
manifest_name="$(jq -er '.file' "$manifest")"
manifest_sha="$(jq -er '.sha256' "$manifest")"
actual_sha="$(sha256sum "$dump" | cut -d' ' -f1)"
size="$(stat -c %s "$dump")"
max_size=$((5 * 1024 * 1024 * 1024))

[[ "$file_name" == "$expected_dump_name" && "$manifest_file_name" == "$expected_manifest_name" ]] || {
  echo "backup filenames do not match package version" >&2; exit 6;
}
[[ "$manifest_name" == "$file_name" ]] || { echo "manifest file name does not match dump" >&2; exit 6; }
[[ "$manifest_sha" == "$actual_sha" ]] || { echo "manifest SHA-256 does not match dump" >&2; exit 6; }
(( size <= max_size )) || { echo "backup exceeds GitLab Generic Package 5 GB per-file limit" >&2; exit 7; }

base="${CI_API_V4_URL%/}/projects/$CI_PROJECT_ID/packages/generic/cryptopredictx-backups/$package_version"
for file in "$dump" "$manifest"; do
  curl --retry 3 --retry-all-errors --fail --silent --show-error \
    --header "JOB-TOKEN: $CI_JOB_TOKEN" \
    --upload-file "$file" "$base/$(basename "$file")"
done

echo "uploaded encrypted backup package version=$package_version dump_size_bytes=$size"
