import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]


def load_cve_intelligence():
    path = ROOT / "backend" / "app" / "services" / "cveIntelligence.py"
    spec = importlib.util.spec_from_file_location("cve_intelligence", path)
    module = importlib.util.module_from_spec(spec)
    app_module = types.ModuleType("app")
    app_module.utils = types.SimpleNamespace()
    with patch.dict(sys.modules, {"app": app_module}):
        spec.loader.exec_module(module)
    return module


class CveIntelligenceTest(unittest.TestCase):
    def test_normalize_official_record(self):
        module = load_cve_intelligence()
        record = {
            "cveMetadata": {
                "state": "PUBLISHED",
                "cveId": "CVE-2026-10001",
                "datePublished": "2026-07-19T00:00:00Z",
                "dateUpdated": "2026-07-19T08:00:00Z",
            },
            "containers": {
                "cna": {
                    "title": "Example product remote code execution vulnerability",
                    "descriptions": [{
                        "lang": "en",
                        "value": "An attacker can execute arbitrary code remotely.",
                    }],
                    "problemTypes": [{
                        "descriptions": [{
                            "lang": "en",
                            "type": "CWE",
                            "cweId": "CWE-94",
                            "description": "CWE-94 Improper Control of Generation of Code",
                        }]
                    }],
                    "affected": [{"vendor": "Example", "product": "Server"}],
                },
                "adp": [{
                    "metrics": [
                        {"cvssV3_1": {
                            "version": "3.1",
                            "baseScore": 9.8,
                            "baseSeverity": "CRITICAL",
                            "vectorString": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
                        }},
                        {"other": {"type": "kev", "content": {"dateAdded": "2026-07-19"}}},
                    ]
                }],
            },
        }

        result = module.normalize_cve_record(record)

        self.assertEqual("CRITICAL", result["severity"])
        self.assertEqual("严重", result["severity_zh"])
        self.assertEqual(9.8, result["cvss_score"])
        self.assertEqual("3.1", result["cvss_version"])
        self.assertIn("远程代码执行", result["vulnerability_type"])
        self.assertIn("CWE-94", result["vulnerability_type"])
        self.assertEqual("CWE-94", result["cwe_id"])
        self.assertTrue(result["known_exploited"])
        self.assertEqual("Example / Server", result["affected_products"])

    def test_unknown_score_is_not_guessed(self):
        module = load_cve_intelligence()
        result = module.normalize_cve_record({
            "cveMetadata": {"cveId": "CVE-2026-10002"},
            "containers": {"cna": {"descriptions": []}},
        })
        self.assertEqual("UNKNOWN", result["severity"])
        self.assertIsNone(result["cvss_score"])


if __name__ == "__main__":
    unittest.main()
