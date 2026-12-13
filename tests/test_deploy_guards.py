import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DeploymentGuardTests(unittest.TestCase):
    def test_pipeline_has_manual_main_deployment(self):
        text = (ROOT / ".gitlab-ci.yml").read_text()
        self.assertIn('when: manual', text)
        self.assertIn('$CI_COMMIT_BRANCH == "main"', text)
        self.assertIn('cryptopredictx-deploy', text)

    def test_pipeline_runs_full_history_secret_scan(self):
        text = (ROOT / ".gitlab-ci.yml").read_text()
        self.assertIn('secret_scan:', text)
        self.assertIn('GIT_DEPTH: "0"', text)
        self.assertIn('gitleaks git --redact --exit-code 1 .', text)
        self.assertIn('secret_scan', text.split('package_production_release:', 1)[1])

    def test_package_script_is_main_only_and_uses_full_sha(self):
        text = (ROOT / "scripts/package-release.sh").read_text()
        self.assertIn('CI_COMMIT_BRANCH:-', text)
        self.assertIn('== main', text)
        self.assertIn('CI_COMMIT_SHA', text)
        self.assertIn('release.tar.gz', text)
        self.assertIn('tar -tzf release.tar.gz', text)
        self.assertIn('sha256sum release.tar.gz', text)
        # The archive must not be written inside the directory it archives.
        self.assertIn('-czf "${WORK}/release.tar.gz" .', text)

    def test_bootstrap_has_explicit_confirmation_and_arm64_gates(self):
        text = (ROOT / "scripts/bootstrap-host.sh").read_text()
        self.assertIn('CONFIRM_CRYPTOPREDICTX_HOST_SETUP:-', text)
        self.assertIn('dpkg --print-architecture', text)
        self.assertIn('postgresql', text)
        self.assertIn("listen_addresses = 'localhost'", text)

    def test_bootstrap_opens_no_public_listener(self):
        text = (ROOT / "scripts/bootstrap-host.sh").read_text()
        # The reverse proxy is deferred until the network design is approved.
        self.assertNotIn('caddy', text.lower())

    def test_deploy_helper_is_fixed_and_has_health_check(self):
        text = (ROOT / "scripts/bootstrap-host.sh").read_text()
        self.assertIn('/usr/local/sbin/cryptopredictx-deploy', text)
        self.assertIn('cryptopredictx-web.service', text)
        self.assertIn('127.0.0.1:8000/health', text)
        self.assertIn('rollback() {', text)
        self.assertIn('"Restart failed; rollback attempted."', text)
        self.assertIn('"Health check failed; rollback attempted."', text)

    def test_deploy_helper_rejects_symlinked_release(self):
        text = (ROOT / "scripts/bootstrap-host.sh").read_text()
        self.assertIn('! -L "${RELEASE}"', text)
        self.assertIn('realpath -e "${RELEASE}"', text)

    def test_deploy_helper_retries_health_check(self):
        text = (ROOT / "scripts/bootstrap-host.sh").read_text()
        self.assertIn('for attempt in $(seq 1 15)', text)

    def test_deploy_helper_reports_first_release_without_rollback(self):
        text = (ROOT / "scripts/bootstrap-host.sh").read_text()
        self.assertIn('No previous release; nothing to roll back', text)
        self.assertIn('rollback || exit 7', text)


if __name__ == "__main__":
    unittest.main()
