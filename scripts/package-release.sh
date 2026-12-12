#!/usr/bin/env bash
set -Eeuo pipefail
: "${CI_COMMIT_SHA:?CI_COMMIT_SHA is required}"
[[ "${CI_COMMIT_SHA}" =~ ^[0-9a-f]{40}$ ]] || { echo "Full commit SHA required." >&2; exit 2; }
[[ "${CI_COMMIT_BRANCH:-}" == main ]] || { echo "Only main can package production releases." >&2; exit 3; }
tar --exclude=.git --exclude=.venv --exclude=__pycache__ -czf release.tar.gz .
test -s release.tar.gz
echo "Packaged ${CI_COMMIT_SHA}. Production activation remains manual."
