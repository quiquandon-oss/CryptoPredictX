> **SUPERSEDED — OUT OF SCOPE — DO NOT EXECUTE**
>
> Owner decision: Oracle Cloud and Google Cloud are excluded from CryptoPredict X. This document is retained only as historical evidence. Do not use it to assess, provision, configure, recover, or deploy infrastructure. No Oracle resource or host is authorised.
>
> Active direction: Supabase + Rust, with GitLab for source control and CI. The €0 feasibility gate is deferred to production-data validation. This does not authorise paid services, new accounts, billing changes, resource creation, or deployment.

---

# GitLab Runner and deployment controls

Status: design only. Do not register a runner until the VM exists and the owner approves the network path.

## Project runner settings

Create a project runner for this private project:

- Description: `cryptopredictx-production-deploy`
- Tag: `cryptopredictx-deploy`
- Run untagged jobs: disabled
- Protected: enabled
- Locked to this project: enabled
- Privileged mode: disabled

Use the current project runner authentication token flow. Enter the token only in the interactive registration prompt on the VM. Do not put it in a command argument, shell history, CI variable, source file, issue or AI chat. If GitLab shows a legacy registration-token flow, stop and check the current GitLab UI instructions.

## Install and register

Use GitLab's official Linux repository instructions:
https://docs.gitlab.com/runner/install/linux-repository/

Then register interactively:

```bash
sudo gitlab-runner register
```

Use:
- URL: `https://gitlab.com`
- Executor: `shell`
- Tags: `cryptopredictx-deploy`
- Run untagged jobs: `false`

Confirm in GitLab that the runner is protected and locked to this project. Do not run merge-request code on this runner. All validation jobs use GitLab shared runners.

If bootstrap ran before Runner was installed:

```bash
sudo usermod -aG cryptopredictx gitlab-runner
sudo systemctl restart gitlab-runner
```

The runner can write release directories only. It must not own service files, PostgreSQL configuration, Caddy configuration, the deploy helper, sudoers files or secrets.

## Deployment flow

1. Merge reviewed code to protected `main`.
2. GitLab shared runner runs tests and shell syntax checks.
3. GitLab shared runner packages the exact main commit as an artifact.
4. A Maintainer manually starts `activate_production`.
5. The protected project runner extracts the artifact into a SHA-named release directory.
6. It calls one root-owned helper through a narrow sudoers rule.
7. The helper validates the SHA, switches the current symlink, restarts the service and checks `http://127.0.0.1:8000/health`.
8. On restart or health-check failure, it attempts to restore the previous release.

The application service and health endpoint do not exist yet. Activation must fail safely until a later application work package installs and tests them.

## Security limitation

A shell runner executes repository scripts on the host. A protected runner reduces exposure but does not make malicious code safe. Only reviewed commits may reach protected `main`. Do not run untrusted merge-request pipelines on the production runner. Do not store cloud credentials on the runner.
