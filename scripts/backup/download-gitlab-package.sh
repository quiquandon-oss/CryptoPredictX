#!/usr/bin/env bash
# Download and verify an encrypted backup from GitLab Generic Package Registry.
# Decryption/restore is a separate step using the offline age identity.
set -euo pipefail
set +x

: "${CI_API_V4_URL:?CI_API_V4_URL is required}"
: "${CI_PROJECT_ID:?CI_PROJECT_ID is required}"
: "${CI_JOB_TOKEN:?CI_JOB_TOKEN is required}"
package_version="${1:?usage: download-gitlab-package.sh PACKAGE_VERSION OUT_DIR}"
out_dir="${2:?usage: download-gitlab-package.sh PACKAGE_VERSION OUT_DIR}"

[[ "$package_version" =~ ^[A-Za-z0-9._-]{1,128}$ ]] || { echo "invalid package version" >&2; exit 2; }
command -v curl >/dev/null || { echo "missing tool: curl" >&2; exit 3; }
command -v jq >/dev/null || { echo "missing tool: jq" >&2; exit 3; }
command -v sha256sum >/dev/null || { echo "missing tool: sha256sum" >&2; exit 3; }

mkdir -p "$out_dir"
base="${CI_API_V4_URL%/}/projects/$CI_PROJECT_ID/packages/generic/cryptopredictx-backups/$package_version"
manifest="$out_dir/cpx-$package_version.manifest.json"
curl --retry 3 --retry-all-errors --fail --silent --show-error \
  --header "JOB-TOKEN: $CI_JOB_TOKEN" \
  --output "$manifest" "$base/cpx-$package_version.manifest.json"

file_name="$(jq -er '.file' "$manifest")"
[[ "$file_name" =~ ^cpx-[A-Za-z0-9T._-]+\.dump\.age$ ]] || { echo "unsafe dump file name in manifest" >&2; exit 4; }
dump="$out_dir/$file_name"
curl --retry 3 --retry-all-errors --fail --silent --show-error \
  --header "JOB-TOKEN: $CI_JOB_TOKEN" \
  --output "$dump" "$base/$file_name"

expected="$(jq -er '.sha256' "$manifest")"
actual="$(sha256sum "$dump" | cut -d' ' -f1)"
[[ "$expected" == "$actual" ]] || { rm -f "$dump"; echo "downloaded backup SHA-256 mismatch" >&2; exit 5; }

echo "downloaded and verified encrypted backup version=$package_version size_bytes=$(stat -c %s "$dump")"
