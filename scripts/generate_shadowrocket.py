from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from routing_contract import check_directive, inline_rule, parse_rule, validate_rules


# ==========================================================
# 路径
# ==========================================================

ROOT = Path(__file__).resolve().parents[1]
SOURCE_INI = ROOT / "Clash-Li.ini"
OUTPUT = ROOT / "generated" / "Shadowrocket.conf"


# ==========================================================
# Shadowrocket 固定基础设置
#
# 这里只保留客户端运行所需的基础设置。
# ==========================================================

GENERAL = """[General]
bypass-system = true
skip-proxy = 192.168.0.0/16,10.0.0.0/8,172.16.0.0/12,127.0.0.1,localhost,*.local,captive.apple.com
udp-policy-not-supported-behaviour = REJECT
block-quic = all-proxy
"""


# ==========================================================
# 数据结构
# ==========================================================

@dataclass(frozen=True)
class Group:
    name: str
    kind: str
    tokens: list[str]


# ==========================================================
# 读取 Clash-Li.ini
# ==========================================================

def parse_ini(path: Path) -> tuple[list[tuple[str, str]], list[Group]]:
    """
    仅读取 Clash-Li.ini 中与 Shadowrocket 生成有关的两类内容：

    1. ruleset=
    2. custom_proxy_group=

    其他参数保持由原有 Subconverter / Clash 体系处理。
    """

    rulesets: list[tuple[str, str]] = []
    groups: list[Group] = []

    text = path.read_text(encoding="utf-8-sig")

    for raw in text.splitlines():
        line = raw.strip()
        check_directive(line)

        if not line or line.startswith((";", "#")):
            continue

        if line.startswith("ruleset="):
            rulesets.append(parse_rule(line))
            continue

        if line.startswith("custom_proxy_group="):
            body = line[len("custom_proxy_group="):]
            parts = body.split("`")

            if len(parts) < 2:
                raise ValueError("Malformed group")

            name = parts[0].strip()
            kind = parts[1].strip()
            tokens = [
                part.strip()
                for part in parts[2:]
                if part.strip()
            ]

            if name and kind:
                groups.append(
                    Group(
                        name=name,
                        kind=kind,
                        tokens=tokens,
                    )
                )

    return rulesets, groups


# ==========================================================
# Token 基础判断
# ==========================================================

def is_url(token: str) -> bool:
    return token.startswith(("http://", "https://"))


def is_params(token: str) -> bool:
    """
    支持当前 INI 中常见形式：

    180,5
    180,5,100

    同时兼容最多四段纯数字参数，
    防止未来参数被误识别为节点正则。
    """
    return bool(
        re.fullmatch(
            r"\d+(?:,\d+){1,3}",
            token,
        )
    )


def parse_params(token: str | None) -> tuple[int, int, int]:
    """
    返回：
        interval
        timeout
        tolerance

    url-test 常见：
        180,5,100

    fallback 常见：
        180,5
    """

    interval = 600
    timeout = 5
    tolerance = 100

    if not token:
        return interval, timeout, tolerance

    parts = token.split(",")

    if len(parts) >= 1 and parts[0].isdigit():
        interval = int(parts[0])

    if len(parts) >= 2 and parts[1].isdigit():
        timeout = int(parts[1])

    if len(parts) >= 3 and parts[2].isdigit():
        tolerance = int(parts[2])

    return interval, timeout, tolerance


# ==========================================================
# custom_proxy_group token 解析
# ==========================================================

def group_refs(tokens: list[str]) -> list[str]:
    """
    INI：
        []🇹🇼台湾
        []DIRECT
        []REJECT

    Shadowrocket：
        🇹🇼台湾
        DIRECT
        REJECT

    只做语法转换，不新增任何引用。
    """
    return [
        token[2:]
        for token in tokens
        if token.startswith("[]")
    ]


def group_regex(tokens: list[str]) -> str | None:
    """
    找到策略组中的节点筛选正则。

    排除：
        []策略组引用
        URL
        数字参数
    """

    for token in tokens:
        if token.startswith("[]"):
            continue

        if is_url(token):
            continue

        if is_params(token):
            continue

        return token

    return None


def group_url(tokens: list[str]) -> str | None:
    """
    返回 INI 中明确写出的测速 URL。

    不在这里人为增加新的业务策略。
    对 url-test / fallback，如果 INI 没写 URL，
    生成时才使用 Shadowrocket 常规测速地址作为纯客户端语法默认值。
    """

    for token in tokens:
        if is_url(token):
            return token

    return None


def group_params(tokens: list[str]) -> tuple[int, int, int]:
    for token in reversed(tokens):
        if is_params(token):
            return parse_params(token)

    return parse_params(None)


# ==========================================================
# RuleSet URL 平台适配
# ==========================================================

def shadowrocket_ruleset_url(url: str) -> str:
    """Preserve upstream rule identity and branch; only change client format."""
    if url.startswith("https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/"):
        return url.replace("/rule/Clash/", "/rule/Shadowrocket/")
    return url


def shadowrocket_ruleset_entries(url: str, policy: str) -> list[str]:
    """Upstream splits large aggregate lists into typed and domain-only files."""
    native = shadowrocket_ruleset_url(url)
    entries = [f"RULE-SET,{native},{policy}"]
    if re.fullmatch(r"https://raw\.githubusercontent\.com/blackmatrix7/ios_rule_script/[^/]+/rule/Shadowrocket/(China|Global)/\1\.list", native):
        entries.append(f"DOMAIN-SET,{native[:-5]}_Domain.list,{policy}")
    return entries


# ==========================================================
# 策略组生成
# ==========================================================

def build_select_line(group: Group) -> str:
    """
    select 严格按照 INI 输出：

    - INI 中有 []引用 -> 输出对应引用
    - 适配组中有正则 -> 输出 policy-regex-filter
    - INI 中没有 DIRECT -> 不补 DIRECT
    - INI 中没有 REJECT -> 不补 REJECT
    - 不生成 policy-select-name
    - 不生成额外“手动组”
    """

    refs = group_refs(group.tokens)
    regex = group_regex(group.tokens)

    pieces = [f"{group.name} = select"]

    if refs:
        pieces.extend(refs)

    if regex:
        pieces.append(
            f"policy-regex-filter={regex}"
        )

    return ",".join(pieces)


def build_url_test_line(group: Group) -> str:
    """
    url-test 严格复用 INI 中：
        []引用
        正则
        URL
        interval / timeout / tolerance

    不增加额外节点或策略组。
    """

    refs = group_refs(group.tokens)
    regex = group_regex(group.tokens)
    url = group_url(group.tokens)
    interval, timeout, tolerance = group_params(group.tokens)

    pieces = [f"{group.name} = url-test"]

    if refs:
        pieces.extend(refs)

    if regex:
        pieces.append(
            f"policy-regex-filter={regex}"
        )

    # URL / 参数属于客户端运行语法，不属于额外业务策略。
    if url is None:
        url = "https://www.gstatic.com/generate_204"

    pieces.extend(
        [
            f"url={url}",
            f"interval={interval}",
            f"timeout={timeout}",
            f"tolerance={tolerance}",
        ]
    )

    return ",".join(pieces)


def build_fallback_line(group: Group) -> str:
    """
    fallback 同时支持：

    1. fallback + []组引用
       例如：
       ⚡低延迟-兜底
       📶高带宽-兜底

    2. fallback + 正则节点池
       例如：
       🇹🇼台湾-自动

    不再出现旧逻辑：
        没有 refs -> 自动补 DIRECT

    INI 没有 DIRECT，就绝不生成 DIRECT。
    """

    refs = group_refs(group.tokens)
    regex = group_regex(group.tokens)
    url = group_url(group.tokens)
    interval, timeout, _ = group_params(group.tokens)

    pieces = [f"{group.name} = fallback"]

    if refs:
        pieces.extend(refs)

    if regex:
        pieces.append(
            f"policy-regex-filter={regex}"
        )

    if url is None:
        url = "https://www.gstatic.com/generate_204"

    pieces.extend(
        [
            f"url={url}",
            f"interval={interval}",
            f"timeout={timeout}",
        ]
    )

    return ",".join(pieces)


def build_group_line(group: Group) -> str | None:
    """
    当前 INI 实际使用：
        select
        url-test
        fallback

    只针对这些已使用类型做 Shadowrocket 适配。
    """

    if group.kind == "select":
        return build_select_line(group)

    if group.kind == "url-test":
        return build_url_test_line(group)

    if group.kind == "fallback":
        return build_fallback_line(group)

    # 不猜测未知策略类型，也不新增替代策略。
    raise ValueError("Unsupported group type")


# ==========================================================
# Shadowrocket 配置生成
# ==========================================================

# Optional experiment. Leave the ordinary recovery pool, primary pools,
# game tests, and fallback groups on the exact source schedule.
SLOW_TRIAL = frozenset({
    "⚠️ 特殊计费节点-自动", "🏷️ 优惠倍率节点-自动", "🔵 电信优选-自动",
    "🔴 联通优选-自动", "📱 移动优选-自动", "🇭🇰香港-自动", "🇯🇵日本-自动",
    "🇸🇬新加坡-自动", "🇰🇷韩国-自动", "🤖 美国-Gemini-自动", "🇺🇸美国-自动",
    "🇩🇪德国-自动", "其他-自动",
})


def generate_shadowrocket(
    rulesets: list[tuple[str, str]],
    groups: list[Group],
    *, resident=False,
) -> str:

    validate_rules(rulesets, groups)
    lines: list[str] = [
        GENERAL.rstrip(),
        "",
        "[Proxy Group]",
        "# ===== 严格由 Clash-Li.ini 自动转换 =====",
    ]

    # ------------------------------------------------------
    # 策略组
    # ------------------------------------------------------

    # Visible native select parents: choose the automatic child or pin a leaf.
    # Never hide a choice, or nest another policy inside an automatic test.
    by_name = {g.name: g for g in groups}
    adapted = []
    for group in groups:
        refs = group_refs(group.tokens)
        if group.kind == "select" and refs:
            target = by_name.get(refs[0])
            if target and target.name == group.name + "-自动":
                tokens = list(group.tokens)
                if not group_regex(tokens):
                    regex = group_regex(target.tokens)
                    if regex:
                        tokens.append(regex)
                adapted.append(Group(group.name, "select", tokens))
                continue
            if target and target.name == group.name + "-兜底":
                primary = by_name[group.name + "-自动"]
                adapted.append(Group(group.name, "select",
                    ["[]" + primary.name, "[]" + target.name] +
                    [t for t in group.tokens if not t.startswith("[]")]))
                continue
        if group.name.endswith("-兜底") and group.kind == "fallback":
            # An explicit ordinary recovery selector. The user can choose the
            # shared ordinary automatic pool or pin a concrete ordinary node.
            # This is NOT an automatic transition from the preferred pool.
            ordinary = by_name["所有-自动"]
            regex = group_regex(ordinary.tokens)
            if ordinary.kind != "url-test" or not regex or group_refs(ordinary.tokens):
                raise ValueError("Invalid ordinary recovery pool")
            adapted.append(Group(group.name, "select", ["[]" + ordinary.name, regex]))
        else:
            adapted.append(group)
    # Shadowrocket regex pools and explicit members must be separate.
    separated = []
    for g in adapted:
        refs, regex = group_refs(g.tokens), group_regex(g.tokens)
        if g.kind == "select" and refs and regex:
            manual = "所有-手动" if g.name.endswith("-兜底") else g.name + "-手动"
            separated.append(Group(g.name, "select", ["[]" + r for r in refs] + ["[]" + manual]))
            if not g.name.endswith("-兜底"):
                separated.append(Group(manual, "select", [regex]))
        else:
            separated.append(g)
    adapted = separated
    for g in adapted:
        if group_refs(g.tokens) and group_regex(g.tokens):
            raise ValueError("Mixed explicit and regex members: " + g.name)
    names = {g.name for g in adapted}
    if len(names) != len(adapted):
        raise ValueError("Duplicate iOS policy name")
    for g in adapted:
        if any(ref not in names and ref not in ("DIRECT", "REJECT")
               for ref in group_refs(g.tokens)):
            raise ValueError("Missing iOS policy dependency: " + g.name)
    for group in adapted:
        if resident and group.name == rulesets[-1][0] and "[]🏠 国内" in group.tokens:
            group = Group(group.name, group.kind, [
                "[]🏠 国内", *(token for token in group.tokens if token != "[]🏠 国内")
            ])
        line = build_group_line(group)
        if resident and group.kind == "url-test" and group.name in SLOW_TRIAL:
            line = line.replace(",interval=180,", ",interval=300,")

        if line:
            lines.append(line)

    # ------------------------------------------------------
    # Rule
    # ------------------------------------------------------

    lines.extend(
        [
            "",
            "[Rule]",
            "# ===== 严格由 Clash-Li.ini ruleset 自动转换 =====",
        ]
    )

    for policy, target in rulesets:

        if target == "[]FINAL":
            lines.append(
                f"FINAL,{policy}"
            )
            continue

        if target.startswith("[]"):
            lines.append(inline_rule(target, policy, ios=True))
            continue

        lines.extend(shadowrocket_ruleset_entries(target, policy))

    lines.append("")

    content = "\n".join(lines)

    # ------------------------------------------------------
    # 只做“不改变策略含义”的安全检查
    # ------------------------------------------------------

    forbidden_generated_content = (
        "policy-select-name=",
    )

    for item in forbidden_generated_content:
        if item in content:
            raise RuntimeError(
                f"生成结果出现禁止字段：{item}"
            )

    return content


# ==========================================================
# MAIN
# ==========================================================

def resident_policy(rulesets, groups):
    """Adapt shared policy for the published Shadowrocket profile only."""
    domestic = "🏠 国内"
    unclassified = "🌐 未分类"
    if rulesets[-1:] != [(domestic, "[]FINAL")]:
        raise ValueError("Expected the shared domestic FINAL for the iOS overlay")
    local_rules = (
        "DOMAIN-SUFFIX,localhost", "DOMAIN-SUFFIX,local", "DOMAIN-SUFFIX,home.arpa",
        "IP-CIDR,127.0.0.0/8", "IP-CIDR,10.0.0.0/8", "IP-CIDR,172.16.0.0/12",
        "IP-CIDR,192.168.0.0/16", "IP-CIDR,169.254.0.0/16", "IP-CIDR,100.64.0.0/10",
        "IP-CIDR6,::1/128", "IP-CIDR6,fc00::/7", "IP-CIDR6,fe80::/10", "GEOIP,CN",
    )
    rules = [*rulesets[:-1], *((domestic, "[]" + rule) for rule in local_rules),
             (unclassified, "[]FINAL")]
    multipliers = (r"(0\.[0-9]+)", r"(1\.0*[1-9][0-9]*|([2-9]|[1-9][0-9]+)(\.[0-9]+)?)")

    def bound_suffix(token):
        for multiplier in multipliers:
            for unit in (r"\s*[xX", r"\s*倍"):
                suffix = multiplier + unit
                token = token.replace(suffix, r"(?:^|[^0-9.])" + suffix)
        return token

    adapted = [Group(group.name, group.kind, [bound_suffix(t) for t in group.tokens])
               for group in groups]
    adapted.append(Group(unclassified, "select", ["[]" + domestic, "[]所有-自动", "[]所有", "[]REJECT"]))
    return rules, adapted


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--resident", action="store_true",
                        help="Write a separate experimental profile")
    separate = parser.parse_args().resident
    output = OUTPUT.with_name("Shadowrocket.resident.conf") if separate else OUTPUT

    if not SOURCE_INI.exists():
        raise FileNotFoundError(
            f"找不到主配置：{SOURCE_INI}"
        )

    rulesets, groups = resident_policy(*parse_ini(SOURCE_INI))

    content = generate_shadowrocket(
        rulesets,
        groups,
        resident=True,
    )

    OUTPUT.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    output.write_text(
        content,
        encoding="utf-8",
    )

    print(
        "Generated:",
        output.relative_to(ROOT),
    )

    print(
        "Rulesets:",
        len(rulesets),
    )

    print(
        "Proxy groups:",
        len(groups),
    )

    print(
        "Source of truth: Clash-Li.ini"
    )

    print(
        "Extra business policies: disabled"
    )

    print(
        "policy-select-name: disabled"
    )


if __name__ == "__main__":
    main()
