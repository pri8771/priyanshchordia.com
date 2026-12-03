"""Keep the recorded BidetFit status intact in the public overlay."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "ventures" / "bidetfit" / "public"


class StatusFreshnessTests(unittest.TestCase):
    def test_public_build_preserves_recorded_health_and_unmeasured_metrics(self):
        source_status = (PUBLIC / "status.json").read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            site = Path(directory)
            (site / "sitemap.xml").write_text(
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>',
                encoding="utf-8",
            )
            target = site / "bidetfit"
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "sync_bidetfit.py"), str(PUBLIC), str(target)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((target / "status.json").read_bytes(), source_status)

        self.assertEqual((PUBLIC / "status.json").read_bytes(), source_status)
        status = json.loads(source_status)
        self.assertTrue(status["health"]["last_public_verified_at"])
        self.assertEqual(status["metrics_observation"]["status"], "unmeasured")
        self.assertIsNone(status["metrics_observation"]["last_observed_at"])
        self.assertIsNone(status["verified_commission_usd"])
        self.assertTrue(all(value is None for value in status["traffic"].values()))
        self.assertEqual(status["active_affiliate_links"], 0)


if __name__ == "__main__":
    unittest.main()
