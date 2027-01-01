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
    def test_rule_refresh_preserves_selectors_and_provider_ids(self):
        import yaml
        source = (ROOT / "Clash-Li.ini").read_text(encoding="utf-8-sig")
        for setting in ("enable_rule_generator", "overwrite_original_rules"):
            self.assertEqual(source.splitlines().count(setting+"=true"), 1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Clash-Li.ini"
            path.write_text(source.replace("/list/AI.list", "/list/Trial.list"), encoding="utf8")
            previous, groups = ios.parse_ini(ROOT / "Clash-Li.ini")
            changed, updated = ios.parse_ini(path)
            self.assertNotEqual(previous, changed)
            for resident in (False, True):
                before = ios.generate_shadowrocket(previous, groups, resident=resident)
                after = ios.generate_shadowrocket(changed, updated, resident=resident)
                self.assertEqual(after.split("[Rule]")[0], before.split("[Rule]")[0])
                self.assertIn("/list/Trial.list", after)
                self.assertEqual(before, after.replace("/list/Trial.list", "/list/AI.list"))
                self.assertFalse(any(x in after.lower() for x in
                                     ("policy-select-name=", "[proxy]\n", "update-url =", "include =")))
            old = yaml.safe_load(android.generate_android(*android.parse_ini(ROOT / "Clash-Li.ini")))
            new = yaml.safe_load(android.generate_android(*android.parse_ini(path)))
            self.assertTrue(new["profile"]["store-selected"])
            self.assertEqual(new["proxy-groups"], old["proxy-groups"])
            self.assertEqual(new["rules"], old["rules"])
            self.assertEqual({k:v["path"] for k,v in new["rule-providers"].items()},
                             {k:v["path"] for k,v in old["rule-providers"].items()})
            self.assertTrue(new["rule-providers"]["rule_01"]["url"].endswith("/list/Trial.list"))

    def test_tail_and_provider_stability(self):
        import yaml
        for module, generate in [(android, android.generate_android), (ios, ios.generate_shadowrocket)]:
            rules, groups = module.parse_ini(ROOT / "Clash-Li.ini")
            self.assertEqual(groups[-1].name, "🌐 未分类")
            self.assertEqual(rules[-2:], [("🏠 国内", "[]GEOIP,CN"), ("🌐 未分类", "[]FINAL")])
            rendered = generate(rules, groups)
            if module is ios:
                group_block = rendered.split("[Proxy Group]")[1].split("[Rule]")[0].strip()
                self.assertTrue(group_block.splitlines()[-1].startswith("🌐 未分类 = select,"))
                self.assertTrue(rendered.rstrip().endswith("GEOIP,CN,🏠 国内\nFINAL,🌐 未分类"))
                self.assertIn("IP-CIDR,fc00::/7,🏠 国内", rendered)
                self.assertIn("🌐 未分类 = select,所有-自动,所有,🏠 国内,REJECT", rendered)
            else:
                config = yaml.safe_load(rendered)
                self.assertEqual(config["proxy-groups"][-1]["name"], "🌐 未分类")
                self.assertEqual(config["rules"][-2:], ["GEOIP,CN,🏠 国内", "MATCH,🌐 未分类"])
                self.assertEqual(len(config["rule-providers"]), 22)
                self.assertIn("IP-CIDR6,fc00::/7,🏠 国内", config["rules"])
                self.assertEqual(config["rules"][21], "RULE-SET,rule_19,🌍 国外")
            for target in ("[]GEOIP,CN,no-resolve", "[]GEOIP,US", "[]IP-CIDR,0.0.0.0/0",
                           "[]IP-CIDR6,10.0.0.0/8", "[]DOMAIN-SUFFIX,com"):
                with self.assertRaises(ValueError):
                    generate(rules[:-2] + [("🏠 国内", target), rules[-1]], groups)
            with self.assertRaises(ValueError):
                generate(rules[:-3] + [rules[-2], rules[-3], rules[-1]], groups)

    def test_resident_is_opt_in_and_reversible(self):
        rules, groups = ios.parse_ini(ROOT / "Clash-Li.ini")
        base = ios.generate_shadowrocket(rules, groups)
        trial = ios.generate_shadowrocket(rules, groups, resident=True)
        self.assertEqual(trial, ios.OUTPUT.with_name("Shadowrocket.resident.conf").read_text(encoding="utf8"))
        self.assertEqual(trial.count(",interval=300,"), 13)
        self.assertEqual(trial.count(",interval=180,"), 5)
        self.assertEqual(trial.replace(",interval=300,", ",interval=180,"), base)
        self.assertEqual(ios.generate_shadowrocket(rules, groups), base)
        self.assertNotIn("policy-select-name=", trial)
        for group in ("所有", "🎮 游戏节点", "⚡ 低延迟", "📶 高带宽", "🇹🇼台湾"):
            line = next(l for l in trial.splitlines() if l.startswith(group+"-自动 = "))
            self.assertIn(",interval=180,", line)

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
