"""Regression tests for the portable Epic content-download ruleset."""
from pathlib import Path
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
RULE_PATH = ROOT / "list/EpicDownload.list"
POSITIVE = [
    "epicgames-download1.akamaized.net",
    "egs-cloudfront-chunks.epicgamescdn.com",
    "download.epicgames.com",
    "download2.epicgames.com",
    "download3.epicgames.com",
    "download4.epicgames.com",
    "fastly-download.epicgames.com",
    "egdownload.fastly-edge.com",
    "cloudflare.epicgamescdn.com",
    "downloadeg1-1251447533.file.myqcloud.com",
    "content-download-egs.distro.on.epicgames.com",
    "edge.content-download-egs.distro.on.epicgames.com",
    "edge.egs-cloudfront-chunks.epicgamescdn.com",
    "epicgames-download0.akamaized.net",
    "epicgames-download2.akamaized.net",
    "epicgames-download3.akamaized.net",
    "epicgames-download4.akamaized.net",
    "epicgames-download5.akamaized.net",
    "epicgames-download6.akamaized.net",
    "epicgames-download7.akamaized.net",
    "epicgames-download8.akamaized.net",
    "epicgames-download9.akamaized.net",
    "download0.epicgames.com",
    "download1.epicgames.com",
    "download5.epicgames.com",
    "download6.epicgames.com",
    "download7.epicgames.com",
    "download8.epicgames.com",
    "download9.epicgames.com"
]
NEGATIVE = [
    "store.epicgames.com",
    "accounts.epicgames.com",
    "tracking.epicgames.com",
    "account-public-service-prod03.ol.epicgames.com",
    "store-content.ak.epicgames.com",
    "library-service.live.use1a.on.epicgames.com",
    "datastorage-public-service-liveegs.live.use1a.on.epicgames.com",
    "datarouter.ol.epicgames.com",
    "api.distro.on.epicgames.com",
    "content-download-egs.distro.on.epicgames.com.example.org",
    "fakecontent-download-egs.distro.on.epicgames.com",
    "other.akamaized.net",
    "other.epicgamescdn.com",
    "other.file.myqcloud.com",
    "other.fastly-edge.com",
    "epicgames.com",
    "distro.on.epicgames.com",
    "download-api.epicgames.com"
]

class EpicRules(unittest.TestCase):
    def test_download_scope(self):
        lines = RULE_PATH.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), len(set(lines)))
        rules = [line.split(",") for line in lines]
        for kind, domain in rules:
            self.assertIn(kind, ("DOMAIN", "DOMAIN-SUFFIX"))
            self.assertRegex(domain, r"^[a-z0-9-]+(?:\.[a-z0-9-]+)+$")
        def matches(host):
            return any(host == domain or
                       (kind == "DOMAIN-SUFFIX" and host.endswith("." + domain))
                       for kind, domain in rules)
        for host in POSITIVE:
            with self.subTest(download=host):
                self.assertTrue(matches(host))
        for host in NEGATIVE:
            with self.subTest(non_download=host):
                self.assertFalse(matches(host))

    def test_generated_provider_contract(self):
        ini = (ROOT / "Clash-Li.ini").read_text(encoding="utf-8")
        rules = [line for line in ini.splitlines() if line.startswith("ruleset=")]
        epic = [line for line in rules if line.endswith("/list/EpicDownload.list")]
        self.assertEqual(len(epic), 1)
        self.assertRegex(epic[0], r"^ruleset=🏠 国内,https://raw\.githubusercontent\.com/Kimbersy/openclash/[a-f0-9]{40}/list/EpicDownload\.list$")
        url = epic[0].split(",", 1)[1]
        for marker in ("/China/China.list", "/Global/Global.list"):
            self.assertLess(rules.index(epic[0]), next(i for i, line in enumerate(rules) if marker in line))
        android = yaml.safe_load((ROOT / "generated/Clash-Meta-Android.template.yaml").read_text(encoding="utf-8"))
        provider = android["rule-providers"]["rule_epic_download"]
        self.assertEqual(provider["url"], url)
        self.assertEqual(provider["behavior"], "classical")
        self.assertEqual(provider["format"], "text")
        self.assertEqual(provider["path"], "./rule_providers/rule_epic_download.list")
        self.assertIn("RULE-SET,rule_epic_download,🏠 国内", android["rules"])
        sr = (ROOT / "generated/Shadowrocket.conf").read_text(encoding="utf-8")
        self.assertIn("RULE-SET," + url + ",🏠 国内", sr.splitlines())

if __name__ == "__main__":
    unittest.main()
