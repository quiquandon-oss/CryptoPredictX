#!/usr/bin/env bash
# Offline mock test for GitLab Generic Package upload/download scripts.
set -euo pipefail
set +x
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/bin" "$work/remote" "$work/out"

cat > "$work/bin/curl" <<'MOCK'
#!/usr/bin/env bash
set -euo pipefail
upload=""
output=""
url=""
header=""
while (($#)); do
  case "$1" in
    --header) header="$2"; shift 2 ;;
    --upload-file) upload="$2"; shift 2 ;;
    --output) output="$2"; shift 2 ;;
    --retry) shift 2 ;;
    --retry-all-errors|--fail|--silent|--show-error) shift ;;
    *) url="$1"; shift ;;
  esac
done
printf '%s\n' "$header|$upload|$output|$url" >> "$MOCK_CURL_LOG"
name="${url##*/}"
if [[ -n "$upload" ]]; then
  cp "$upload" "$MOCK_UPLOAD_DIR/$name"
elif [[ -n "$output" ]]; then
  cp "$MOCK_UPLOAD_DIR/$name" "$output"
else
  echo "mock curl received no transfer operation" >&2
  exit 90
fi
MOCK

chmod +x "$work/bin/curl"
printf 'encrypted-test-dump' > "$work/out/cpx-20261213T170000Z.dump.age"
sha="$(sha256sum "$work/out/cpx-20261213T170000Z.dump.age" | cut -d' ' -f1)"
cat > "$work/out/cpx-20261213T170000Z.manifest.json" <<JSON
{"file":"cpx-20261213T170000Z.dump.age","sha256":"$sha"}
JSON

export PATH="$work/bin:$PATH"
export MOCK_UPLOAD_DIR="$work/remote"
export MOCK_CURL_LOG="$work/curl.log"
export CI_API_V4_URL="https://gitlab.example/api/v4"
export CI_PROJECT_ID="123"
export CI_JOB_TOKEN="mock-job-token"
export BACKUP_UPLOAD_ENABLED=true

upload_output="$(bash "$here/upload-gitlab-package.sh" \
  "$work/out/cpx-20261213T170000Z.dump.age" \
  "$work/out/cpx-20261213T170000Z.manifest.json" \
  "20261213T170000Z" 2>&1)"
[[ "$upload_output" != *"$CI_JOB_TOKEN"* ]] || { echo "FAIL: upload output exposed token" >&2; exit 9; }

download_output="$(bash "$here/download-gitlab-package.sh" "20261213T170000Z" "$work/downloaded" 2>&1)"
[[ "$download_output" != *"$CI_JOB_TOKEN"* ]] || { echo "FAIL: download output exposed token" >&2; exit 9; }
cmp "$work/out/cpx-20261213T170000Z.dump.age" "$work/downloaded/cpx-20261213T170000Z.dump.age"
grep -q 'JOB-TOKEN: mock-job-token' "$MOCK_CURL_LOG"
if grep -q 'mock-job-token' "$work/out/"*.json; then
  echo "FAIL: token found in manifest" >&2; exit 10
fi
echo "PASS: GitLab package upload/download and checksum verification (mocked; no network)"
