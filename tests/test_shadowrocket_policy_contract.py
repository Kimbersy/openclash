"""Offline policy contract, NOT a Shadowrocket runtime simulator.

Checks generated choices, source preservation, ordinary-node boundaries, and
the failure modes seen after collapsing or hiding groups. No live subscriptions.
"""
import os
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from generate_shadowrocket import generate_shadowrocket, parse_ini, resident_policy
from routing_contract import inline_rule
SOURCE = ROOT / "Clash-Li.ini"
OUTPUT = Path(os.environ.get("SHADOWROCKET_CONFIG", str(ROOT / "generated/Shadowrocket.conf")))
PRIMARY = ("⚡ 低延迟", "📶 高带宽")
ORDINARY = "所有-自动"
SPECIAL = "⚠️ 特殊计费节点"
DISCOUNT = "🏷️ 优惠倍率节点"
GAME = "🎮 游戏节点"
GEMINI = "🤖 美国-Gemini"
AUTO_TYPES = {"url-test", "fallback"}
BUILTINS = {"DIRECT", "REJECT"}

def source_contract():
    groups, rules = {}, []
    source_rules, source_groups = resident_policy(*parse_ini(SOURCE))
    lines = ["custom_proxy_group=" + "`".join([g.name, g.kind, *g.tokens]) for g in source_groups]
    lines += [f"ruleset={policy},{target}" for policy, target in source_rules]
    for line in lines:
        if line.startswith("custom_proxy_group="):
            name, kind, *tokens = line.split("=", 1)[1].split("`")
            refs = [t[2:] for t in tokens if t.startswith("[]")]
            patterns = [t for t in tokens if not t.startswith(("[]", "http://", "https://"))
                        and not re.fullmatch(r"\d+(?:,\d+)+", t)]
            if len(patterns) > 1:
                raise AssertionError("Unsupported multiple filters")
            groups[name] = (kind, refs, patterns[0] if patterns else None)
        elif line.startswith("ruleset="):
            policy, target = line.split("=", 1)[1].split(",", 1)
            if target == "[]FINAL":
                rules.append("FINAL," + policy)
            elif target.startswith("[]"):
                rules.append(inline_rule(target, policy, ios=True))
            else:
                if "raw.githubusercontent.com/blackmatrix7/ios_rule_script/" in target:
                    target = target.replace("/rule/Clash/", "/rule/Shadowrocket/")
                rules.append("RULE-SET," + target + "," + policy)
                if any(target.endswith("/Shadowrocket/" + name + "/" + name + ".list")
                       for name in ("China", "Global")) and "raw.githubusercontent.com/blackmatrix7/ios_rule_script/" in target:
                    rules.append("DOMAIN-SET," + target[:-5] + "_Domain.list," + policy)
    return groups, rules

def parse_artifact(path=OUTPUT):
    groups, rules, section = {}, [], ""
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("["):
            section = line
        elif section == "[Proxy Group]":
            name, body = map(str.strip, line.split("=", 1))
            kind, *tokens = map(str.strip, body.split(","))
            refs, opts = [], {}
            for token in tokens:
                if "=" in token:
                    key, val = token.split("=", 1)
                    if key in opts:
                        raise AssertionError("Duplicate option: " + name)
                    opts[key] = val
                else:
                    refs.append(token)
            if name in groups:
                raise AssertionError("Duplicate group: " + name)
            groups[name] = (kind, refs, opts)
        elif section == "[Rule]":
            rules.append(line)
    return groups, rules

class ShadowrocketContract(unittest.TestCase):
    def test_published_resident_defaults(self):
        profile = OUTPUT.read_text(encoding="utf8")
        self.assertEqual(profile, generate_shadowrocket(
            *resident_policy(*parse_ini(SOURCE)), resident=True
        ))
        self.assertEqual(profile.count(",interval=300,"), 13)
        self.assertEqual(self.rules[-2:], ["GEOIP,CN,🏠 国内", "FINAL,🌐 未分类"])
        self.assertEqual(self.groups["🌐 未分类"][1], ["🏠 国内", "所有-自动", "所有", "REJECT"])
        self.assertEqual(self.groups["🏠 国内"][1], ["DIRECT", "REJECT"])

    @classmethod
    def setUpClass(cls):
        cls.source, cls.expected_rules = source_contract()
        cls.groups, cls.rules = parse_artifact()

    def test_rule_order_and_group_set(self):
        self.assertEqual(self.rules, self.expected_rules)
        expected = {n + "-手动" for n, (k, refs, _) in self.source.items() if k == "select" and refs and refs[0] in {n + "-自动", n + "-兜底"}}
        self.assertEqual(set(self.groups), set(self.source) | expected)

    def test_graph_and_visible_automatic_leaves(self):
        for name, (kind, refs, opts) in self.groups.items():
            with self.subTest(group=name):
                self.assertIn(kind, AUTO_TYPES | {"select"})
                self.assertTrue(opts.get("hidden", "0") == "0")
                self.assertNotIn("policy-select-name", opts)
                self.assertFalse(refs and "policy-regex-filter" in opts)
                self.assertTrue(set(refs) <= self.groups.keys() | BUILTINS)
                if kind in AUTO_TYPES:
                    self.assertEqual(refs, [])
                    self.assertTrue(opts.get("policy-regex-filter"))
                    self.assertTrue(opts.get("url", "").startswith("https://"))
                    self.assertGreater(int(opts["interval"]), 0)
                    self.assertGreater(int(opts["timeout"]), 0)
        def visit(name, stack):
            if name in BUILTINS:
                return
            self.assertNotIn(name, stack)
            for child in self.groups[name][1]:
                visit(child, stack | {name})
        for name in self.groups:
            visit(name, set())

    def test_preserve_source_manual_and_auto_choices(self):
        for name, (kind, refs, pattern) in self.source.items():
            if name in {p + "-兜底" for p in PRIMARY}:
                continue
            with self.subTest(group=name):
                self.assertIn(name, self.groups)
                actual_kind, actual_refs, opts = self.groups[name]
                if name in PRIMARY:
                    self.assertEqual(actual_kind, "select")
                    self.assertEqual(actual_refs, [name + "-自动", name + "-兜底", name + "-手动"])
                    self.assertEqual(self.groups[name + "-手动"], ("select", [], {"policy-regex-filter": pattern}))
                elif kind == "select" and refs and refs[0] == name + "-自动":
                    self.assertEqual(actual_kind, "select")
                    self.assertEqual(actual_refs, refs + [name + "-手动"])
                    self.assertEqual(self.groups[name + "-手动"], ("select", [], {"policy-regex-filter": pattern or self.source[refs[0]][2]}))
                    self.assertIn(self.groups[refs[0]][0], AUTO_TYPES)
                else:
                    self.assertEqual((actual_kind, actual_refs), (kind, refs))
                    self.assertEqual(opts.get("policy-regex-filter"), pattern)
        self.assertEqual(self.groups["🇹🇼台湾-自动"][0], "fallback")

    def test_recovery_manual_or_ordinary_auto_no_cross_preferred_pool(self):
        ordinary_filter = self.source[ORDINARY][2]
        for name in PRIMARY:
            kind, refs, opts = self.groups[name + "-兜底"]
            self.assertEqual(kind, "select", name + " recovery must permit a fixed ordinary node")
            self.assertEqual(refs, [ORDINARY, "所有-手动"])
            self.assertEqual(self.groups["所有-手动"], ("select", [], {"policy-regex-filter": ordinary_filter}))
            self.assertEqual(self.groups[name + "-自动"][2]["policy-regex-filter"],
                             self.source[name + "-自动"][2])

    def test_synthetic_node_membership_and_billing_isolation(self):
        nodes = [
            "香港 HK 01", "香港 HK 02", "台湾 TW 01", "日本 JP 01",
            "新加坡 SG 01", "韩国 KR 01", "美国 US 01", "德国 DE 01",
            "法国普通 01", "香港 电信 01", "香港 联通 01", "香港 移动 01",
            "香港 低延迟 01", "日本 高带宽 01", "香港 低延迟 2x",
            "日本 高带宽 0.5x", "美国 Gemini 01", "日本 游戏 01",
            "香港 VIP6 低延迟", "台湾 无端口限制", "香港 当前账户等级小于节点等级",
        ]
        def pool(group):
            self.assertIn(group, self.groups)
            if group.endswith("-兜底"):
                group = "所有-手动"
            elif group + "-手动" in self.groups:
                group += "-手动"
            self.assertIn("policy-regex-filter", self.groups[group][2])
            pattern = self.groups[group][2]["policy-regex-filter"]
            return {node for node in nodes if re.search(pattern, node)}
        excluded = set(nodes[14:])
        self.assertEqual(pool(ORDINARY), set(nodes) - excluded)
        self.assertEqual(pool(PRIMARY[0] + "-自动"), {"香港 低延迟 01"})
        self.assertEqual(pool(PRIMARY[1] + "-自动"), {"日本 高带宽 01"})
        for parent in PRIMARY:
            self.assertEqual(pool(parent), pool(parent + "-自动"))
            self.assertEqual(pool(parent + "-兜底"), pool(ORDINARY))
        for group, needle in [(SPECIAL, nodes[14]), (DISCOUNT, nodes[15]),
                              (GEMINI, nodes[16]), (GAME, nodes[17])]:
            self.assertIn(needle, pool(group))
            self.assertNotIn(needle, pool(ORDINARY))
        for name, (kind, refs, opts) in self.groups.items():
            if kind == "select" and refs and refs[0] == name + "-自动":
                self.assertEqual(pool(name), pool(refs[0]), name)

if __name__ == "__main__":
    unittest.main()
