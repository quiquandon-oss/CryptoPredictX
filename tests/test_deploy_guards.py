import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DeploymentGuardTests(unittest.TestCase):
    def test_pipeline_has_manual_main_deployment(self):
        text = (ROOT / ".gitlab-ci.yml").read_text()
        self.assertIn('when: manual', text)
        self.assertIn('$CI_COMMIT_BRANCH == "main"', text)
        self.assertIn('cryptopredictx-deploy', text)

    def test_package_script_is_main_only_and_uses_full_sha(self):
        text = (ROOT / "scripts/package-release.sh").read_text()
        self.assertIn('CI_COMMIT_BRANCH:-', text)
        self.assertIn('== main', text)
        self.assertIn('CI_COMMIT_SHA', text)
        self.assertIn('release.tar.gz', text)

    def test_bootstrap_has_explicit_confirmation_and_arm64_gates(self):
        text = (ROOT / "scripts/bootstrap-host.sh").read_text()
        self.assertIn('CONFIRM_CRYPTOPREDICTX_HOST_SETUP:-', text)
        self.assertIn('dpkg --print-architecture', text)
        self.assertIn('postgresql', text)
        self.assertIn("listen_addresses = 'localhost'", text)

    def test_deploy_helper_is_fixed_and_has_health_check(self):
        text = (ROOT / "scripts/bootstrap-host.sh").read_text()
        self.assertIn('/usr/local/sbin/cryptopredictx-deploy', text)
        self.assertIn('cryptopredictx-web.service', text)
        self.assertIn('127.0.0.1:8000/health', text)
        self.assertIn('rollback() {', text)
        self.assertIn('then rollback; echo "Restart failed; rollback attempted."', text)
        self.assertIn('rollback; echo "Health check failed; rollback attempted."', text)


if __name__ == "__main__":
    unittest.main()
