#!/usr/bin/env bash
set -Eeuo pipefail
: "${CI_COMMIT_SHA:?CI_COMMIT_SHA is required}"
[[ "${CI_COMMIT_SHA}" =~ ^[0-9a-f]{40}$ ]] || { echo "Full commit SHA required." >&2; exit 2; }
[[ "${CI_COMMIT_BRANCH:-}" == main ]] || { echo "Only main can package production releases." >&2; exit 3; }
# Build the archive outside the directory it archives, then move it into place.
WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT
tar --exclude=.git --exclude=.venv --exclude=__pycache__ --exclude=release.tar.gz --exclude=release.tar.gz.sha256 -czf "${WORK}/release.tar.gz" .
mv "${WORK}/release.tar.gz" release.tar.gz
test -s release.tar.gz
tar -tzf release.tar.gz >/dev/null
sha256sum release.tar.gz > release.tar.gz.sha256
sha256sum -c release.tar.gz.sha256
echo "Packaged ${CI_COMMIT_SHA}. Production activation remains manual."
