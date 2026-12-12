#!/usr/bin/env bash
set -Eeuo pipefail

# Guarded first-run setup. No OCI resources or network rules are changed.
# Run only on an owner-approved, fresh Ubuntu ARM64 VM.
if [[ "${EUID}" -ne 0 ]]; then echo "Run as root." >&2; exit 1; fi
if [[ "${CONFIRM_CRYPTOPREDICTX_HOST_SETUP:-}" != "YES" ]]; then
  echo "Set CONFIRM_CRYPTOPREDICTX_HOST_SETUP=YES after review." >&2; exit 1
fi
# shellcheck source=/dev/null
. /etc/os-release
if [[ "${ID:-}" != ubuntu || ! "${VERSION_ID:-}" =~ ^(22\.04|24\.04)$ ]]; then
  echo "Ubuntu 22.04 or 24.04 LTS is required." >&2; exit 1
fi
if [[ "$(dpkg --print-architecture)" != arm64 ]]; then echo "ARM64 is required." >&2; exit 1; fi

export DEBIAN_FRONTEND=noninteractive
apt-get update
# The reverse proxy is not installed here. It is added with an approved network design.
apt-get install -y --no-install-recommends ca-certificates curl python3 python3-venv python3-pip postgresql postgresql-contrib

getent group cryptopredictx >/dev/null || groupadd --system cryptopredictx
id cryptopredictx >/dev/null 2>&1 || useradd --system --gid cryptopredictx --home-dir /var/lib/cryptopredictx --create-home --shell /usr/sbin/nologin cryptopredictx
if id gitlab-runner >/dev/null 2>&1; then usermod -aG cryptopredictx gitlab-runner; fi

install -d -o root -g cryptopredictx -m 0750 /opt/cryptopredictx
install -d -o root -g cryptopredictx -m 2770 /opt/cryptopredictx/releases
install -d -o cryptopredictx -g cryptopredictx -m 0750 /var/lib/cryptopredictx
install -d -o root -g cryptopredictx -m 0750 /etc/cryptopredictx

PG_CONF="$(find /etc/postgresql -name postgresql.conf -type f | sort | tail -n 1)"
if [[ -z "${PG_CONF}" ]]; then echo "PostgreSQL config not found." >&2; exit 1; fi
if grep -qE '^[#[:space:]]*listen_addresses[[:space:]]*=' "${PG_CONF}"; then
  sed -i "s/^[#[:space:]]*listen_addresses[[:space:]]*=.*/listen_addresses = 'localhost'/" "${PG_CONF}"
else
  printf "\nlisten_addresses = 'localhost'\n" >> "${PG_CONF}"
fi
systemctl enable --now postgresql
systemctl restart postgresql

cat > /usr/local/sbin/cryptopredictx-deploy <<'DEPLOY'
#!/usr/bin/env bash
set -Eeuo pipefail
[[ "${EUID}" -eq 0 ]] || { echo "Use sudo." >&2; exit 1; }
SHA="${1:-}"
[[ "${SHA}" =~ ^[0-9a-f]{40}$ ]] || { echo "Invalid full commit SHA." >&2; exit 2; }
ROOT=/opt/cryptopredictx
RELEASE="${ROOT}/releases/${SHA}"
CURRENT="${ROOT}/current"
# The runner can write to releases/. Accept only a real directory inside releases/.
[[ -d "${RELEASE}" && ! -L "${RELEASE}" && -f "${RELEASE}/README.md" ]] || { echo "Release missing or not a real directory." >&2; exit 3; }
[[ "$(realpath -e "${RELEASE}")" == "${ROOT}/releases/${SHA}" ]] || { echo "Release path is outside the releases directory." >&2; exit 3; }
systemctl cat cryptopredictx-web.service >/dev/null 2>&1 || { echo "Application service is not installed yet." >&2; exit 4; }
PREVIOUS=""
[[ -L "${CURRENT}" ]] && PREVIOUS="$(readlink -f "${CURRENT}")"
ln -sfn "${RELEASE}" "${ROOT}/current.next"
mv -Tf "${ROOT}/current.next" "${CURRENT}"
rollback() {
  if [[ -z "${PREVIOUS}" ]]; then
    echo "No previous release; nothing to roll back. current still points to ${SHA}." >&2
    return 1
  fi
  ln -sfn "${PREVIOUS}" "${ROOT}/current.next"
  mv -Tf "${ROOT}/current.next" "${CURRENT}"
  systemctl restart cryptopredictx-web.service || true
}
healthy() {
  local attempt
  for attempt in $(seq 1 15); do
    if curl --fail --silent --show-error --max-time 5 http://127.0.0.1:8000/health >/dev/null; then return 0; fi
    echo "Health check attempt ${attempt}/15 failed." >&2
    sleep 2
  done
  return 1
}
if ! systemctl restart cryptopredictx-web.service; then
  rollback || exit 7
  echo "Restart failed; rollback attempted." >&2; exit 5
fi
if ! healthy; then
  rollback || exit 7
  echo "Health check failed; rollback attempted." >&2; exit 6
fi
echo "Activated ${SHA}."
DEPLOY
chmod 0750 /usr/local/sbin/cryptopredictx-deploy
chown root:root /usr/local/sbin/cryptopredictx-deploy
printf '%s\n' 'gitlab-runner ALL=(root) NOPASSWD: /usr/local/sbin/cryptopredictx-deploy' > /etc/sudoers.d/cryptopredictx-deploy
chmod 0440 /etc/sudoers.d/cryptopredictx-deploy
visudo -cf /etc/sudoers.d/cryptopredictx-deploy

echo "Host setup complete. No SSH, firewall, OCI route, IP, NAT or security-list changes were made."
echo "No reverse proxy or public listener was installed."
echo "If GitLab Runner is installed later, add it to cryptopredictx group and restart it."
