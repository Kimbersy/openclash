"""Portable Apple TV video-only supplemental rule regression."""
from pathlib import Path
import re
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
GROUP = "🍎 AppleTV+"
ID = "rule_apple_tv_video"
HOSTS = (
    "hls-svod.itunes.apple.com",
    "hls-svod-aoc-ve.itunes.g.aaplimg.com",
    "hls-svod-ve.itunes.g.aaplimg.com",
)
NEGATIVE = (
    "itunes.apple.com", "buy.itunes.apple.com", "music.apple.com",
    "apple.com", "icloud.com", "aaplimg.com", "itunes.g.aaplimg.com",
    "vod-fa-svod.v.aaplimg.com", "tv.v.aaplimg.com",
    "other.akamaized.net", "other.apple.com.akadns.net",
    "other.itunes.g.aaplimg.com", "hls-svod.itunes.apple.com.example.org",
    "fakehls-svod.itunes.apple.com",
)
class AppleTVVideo(unittest.TestCase):
    def test_narrow_exact_scope(self):
        rules = (ROOT / "list/AppleTVVideo.list").read_text().splitlines()
        self.assertEqual(rules, ["DOMAIN," + h for h in HOSTS])
        for host in NEGATIVE:
            self.assertNotIn("DOMAIN," + host, rules)
        self.assertEqual(len(set(rules)), len(rules))

    def test_three_client_contract(self):
        ini = (ROOT / "Clash-Li.ini").read_text()
        rules = [s for s in ini.splitlines() if s.startswith("ruleset=")]
        line, = [s for s in rules if s.endswith("/list/AppleTVVideo.list")]
        self.assertRegex(line, r"^ruleset=🍎 AppleTV\+,https://raw\.githubusercontent\.com/Kimbersy/openclash/[a-f0-9]{40}/list/AppleTVVideo\.list$")
        url = line.split(",", 1)[1]
        original, = [s for s in rules if s.endswith("/AppleTV/AppleTV.list")]
        self.assertEqual(rules.index(line) + 1, rules.index(original))
        for marker in ("/China/China.list", "/Global/Global.list"):
            self.assertLess(rules.index(line), next(i for i,s in enumerate(rules) if marker in s))
        group, = [s for s in ini.splitlines() if s.startswith("custom_proxy_group=" + GROUP + chr(96))]
        self.assertIn("[]DIRECT", group)
        self.assertIn("[]📶 高带宽", group)
        android = yaml.safe_load((ROOT / "generated/Clash-Meta-Android.template.yaml").read_text())
        providers = android["rule-providers"]
        new = providers[ID]
        self.assertEqual(new["url"], url)
        self.assertEqual(new["behavior"], "classical")
        self.assertEqual(new["format"], "text")
        self.assertEqual(new["path"], "./rule_providers/" + ID + ".list")
        self.assertTrue(providers["rule_08"]["url"].endswith("/AppleTV/AppleTV.list"))
        self.assertTrue(providers["rule_16"]["url"].endswith("/China/China.list"))
        self.assertTrue(providers["rule_19"]["url"].endswith("/Global/Global.list"))
        for key, provider in providers.items():
            self.assertEqual(provider["path"], "./rule_providers/" + key + ".list")
        self.assertEqual(len({p["path"] for p in providers.values()}),len(providers))
        ar = android["rules"]
        self.assertEqual(ar.index("RULE-SET," + ID + "," + GROUP) + 1, ar.index("RULE-SET,rule_08," + GROUP))
        ag, = [g for g in android["proxy-groups"] if g["name"] == GROUP]
        self.assertIn("DIRECT", ag["proxies"])
        self.assertIn("📶 高带宽", ag["proxies"])
        sr = (ROOT / "generated/Shadowrocket.conf").read_text().splitlines()
        sr_old, = [s for s in sr if "/rule/Shadowrocket/AppleTV/AppleTV.list," in s]
        self.assertEqual(sr.index("RULE-SET," + url + "," + GROUP) + 1, sr.index(sr_old))
        sg, = [s for s in sr if s.startswith(GROUP + " = ")]
        self.assertIn("DIRECT", sg.split(","))
        self.assertIn("📶 高带宽", sg.split(","))

if __name__ == "__main__":
    unittest.main()
