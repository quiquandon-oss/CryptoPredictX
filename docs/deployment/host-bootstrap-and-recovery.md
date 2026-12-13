> **SUPERSEDED — OUT OF SCOPE — DO NOT EXECUTE**
>
> Owner decision: Oracle Cloud and Google Cloud are excluded from CryptoPredict X. This document is retained only as historical evidence. Do not use it to assess, provision, configure, recover, or deploy infrastructure. No Oracle resource or host is authorised.
>
> Active direction: Supabase + Rust, with GitLab for source control and CI. The €0 feasibility gate is deferred to production-data validation. This does not authorise paid services, new accounts, billing changes, resource creation, or deployment.

---

# Host bootstrap and recovery

Status: prepared for review. No VM has been created or configured.

## Preconditions

Do not run host setup until:
- Oracle home region, A1 quota and usage, storage, backup count and image eligibility are verified.
- The selected network path and every resource cost are verified as €0.
- Olivier gives separate written approval to provision.
- The VM is Ubuntu 22.04 or 24.04 LTS on ARM64.
- Owner SSH access is tested in a second session before any SSH hardening.
- The application endpoint and inbound network rules are agreed.

The bootstrap does not change OCI networking, SSH, UFW, security lists, NSGs, public IPs, NAT gateways or route tables. Do not enable a host firewall or change SSH until the actual ingress path is known and a second login has been tested.

## Host bootstrap

Review `scripts/bootstrap-host.sh`. Run only after all preconditions pass:

```bash
sudo CONFIRM_CRYPTOPREDICTX_HOST_SETUP=YES bash scripts/bootstrap-host.sh
```

It accepts Ubuntu 22.04 or 24.04 LTS on ARM64. It installs Python and PostgreSQL. It does not install or start a reverse proxy or any public listener; Caddy is added later with the approved network design. It creates a non-login application account and controlled directories. It configures PostgreSQL to listen on localhost only. It installs a root-owned deployment helper and a narrow sudoers rule.

It does not create an OCI resource, database password, public endpoint or firewall rule.

## Application service contract

A later work package must install `/etc/systemd/system/cryptopredictx-web.service`, run the application as `cryptopredictx`, and provide `http://127.0.0.1:8000/health`. Secrets belong in root-owned files under `/etc/cryptopredictx`, not in Git. Caddy configuration requires an approved network design.

The deploy helper refuses activation if the service does not exist. This is expected now.

## Failed deployment

1. Read the GitLab job log. Do not paste secrets into the issue.
2. The helper attempts to restore the previous release after restart or health-check failure.
3. Inspect `systemctl status cryptopredictx-web.service` and `journalctl -u cryptopredictx-web.service -n 100 --no-pager`.
4. If automatic rollback failed, identify the previous symlink target before restoring it.
5. Keep the failed release for diagnosis.

## Host failure or Oracle reclamation

1. Treat the VM as replaceable. Oracle may reclaim idle Always Free A1 compute.
2. Keep source and deployment configuration in private GitLab.
3. Restore only from a recent, verified database backup. A backup on the failed VM is not sufficient.
4. Re-check current Always Free eligibility, home region, quota, capacity and €0 network path before creating a replacement.
5. Run the reviewed bootstrap script.
6. Restore PostgreSQL. Verify schema, row counts, latest data timestamp and application health.
7. Register a new protected project runner. Revoke the old runner if the old VM may be compromised.
8. Record recovery time, data-loss window and evidence in QUI-34.

## Open limitations

- No database backup destination is selected. Do not use Object Storage until account-specific free allowance is confirmed.
- No TLS endpoint is configured. Do not assume public IPv4 or NAT Gateway is free.
- No application service exists. Production activation must remain unavailable until the service and health endpoint are implemented and tested.
