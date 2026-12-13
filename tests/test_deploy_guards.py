import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DescopedInfrastructureTests(unittest.TestCase):
    def test_pipeline_is_validation_only(self):
        text = (ROOT / ".gitlab-ci.yml").read_text()
        self.assertIn("stages:", text)
        self.assertIn("- validate", text)
        self.assertNotIn("package_production_release", text)
        self.assertNotIn("activate_production", text)
        self.assertNotIn("cryptopredictx-deploy", text)

    def test_oracle_host_bootstrap_fails_closed(self):
        text = (ROOT / "scripts/bootstrap-host.sh").read_text()
        self.assertIn("OUT OF SCOPE", text)
        self.assertIn("exit 1", text)
        self.assertNotIn("apt-get install", text)
        self.assertNotIn("systemctl enable", text)


if __name__ == "__main__":
    unittest.main()
