"""Exercise both real generators; no network or real subscriptions."""
import sys
import tempfile
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import generate_android as android
import generate_shadowrocket as ios

class Contract(unittest.TestCase):
    def test_reject_ignored_input(self):
        for module, generate in [(android, android.generate_android), (ios, ios.generate_shadowrocket)]:
            for invalid in ["ruleset =DIRECT,[]FINAL", "custom_proxy_group=broken",
                            "custom_proxy_group=x`invalid`[]DIRECT",
                            "custom_proxy_group=x`select`[]missing",
                            "ruleset=DIRECT,https://example.org/list,extra",
                            "overwrite_original_rules=false"]:
                with tempfile.TemporaryDirectory() as d, self.subTest(case=invalid, client=module.__name__):
                    p = Path(d) / "input.ini"
                    p.write_text(invalid + "\nruleset=DIRECT,[]FINAL\n", encoding="utf8")
                    with self.assertRaises(ValueError):
                        generate(*module.parse_ini(p))

    def test_baseline_and_negative_cases(self):
        for module, generate in [(android, android.generate_android), (ios, ios.generate_shadowrocket)]:
            rules, groups = module.parse_ini(ROOT / "Clash-Li.ini")
            self.assertEqual(generate(rules, groups), module.OUTPUT.read_text(encoding="utf-8"))
            for invalid in [rules[:-1], rules + [rules[-1]], [rules[-1]] + rules[:-1],
                            rules[:-1] + [(rules[-1][0], "[]GEOIP,CN"), rules[-1]],
                            rules[:-1] + [("UNKNOWN", "[]FINAL")],
                            rules[:-1] + [(rules[-1][0], "not-a-url"), rules[-1]]]:
                with self.subTest(module=module.__name__, invalid=invalid[-1]):
                    with self.assertRaises(ValueError):
                        generate(invalid, groups)
            for bad in ["ruleset=missing", "ruleset=,[]FINAL", "ruleset=DIRECT,"]:
                with tempfile.TemporaryDirectory() as d:
                    p = Path(d) / "bad.ini"
                    p.write_text(bad, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        module.parse_ini(p)

if __name__ == "__main__":
    unittest.main()
