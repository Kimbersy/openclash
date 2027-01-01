"""Shared fail-closed source rule contract. No client-specific routing defaults."""
from urllib.parse import urlsplit
from ipaddress import ip_network


def inline_rule(target, policy, *, ios=False):
    """Render only the supported local exceptions and resolving CN test."""
    parts = target[2:].split(",")
    kind = parts[0]
    if parts == ["GEOIP", "CN"]:
        return f"GEOIP,CN,{policy}"
    if kind == "DOMAIN-SUFFIX" and len(parts) == 2 and parts[1] in {"localhost", "local", "home.arpa"}:
        return f"{target[2:]},{policy}"
    if kind in {"IP-CIDR", "IP-CIDR6"} and len(parts) == 2:
        net = ip_network(parts[1])
        if (kind == "IP-CIDR6") != (net.version == 6) or str(net) != parts[1]:
            raise ValueError("Invalid CIDR family or prefix")
        local = ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                 "169.254.0.0/16", "100.64.0.0/10", "::1/128", "fc00::/7", "fe80::/10")
        if str(net) in local:
            return f"{'IP-CIDR' if ios else kind},{net},{policy}"
    raise ValueError("Unsupported inline rule")

def check_directive(line):
    if line and not line.startswith(("#", ";", "ruleset=", "custom_proxy_group=")) and line not in {
        "enable_rule_generator=true", "overwrite_original_rules=true"
    }:
        raise ValueError("Unsupported INI directive")

def validate_rules(rulesets, groups):
    names = {g.name for g in groups} | {"DIRECT", "REJECT"}
    if len(names) != len(groups) + 2:
        raise ValueError("Duplicate or reserved group")
    for g in groups:
        if not g.name or g.kind not in {"select", "fallback", "url-test"} or not g.tokens:
            raise ValueError("Unsupported group")
        for token in g.tokens:
            if token.startswith("[]") and token[2:] not in names:
                raise ValueError("Unresolved group reference")
    if not rulesets or rulesets[-1][1] != "[]FINAL":
        raise ValueError("Exactly one terminal FINAL is required")
    if sum(target == "[]FINAL" for _, target in rulesets) != 1:
        raise ValueError("Exactly one terminal FINAL is required")
    inline = set()
    for i, (policy, target) in enumerate(rulesets):
        if policy not in names:
            raise ValueError("Unknown rule policy: " + policy)
        if target == "[]FINAL":
            continue
        if target.startswith("[]"):
            if target in inline:
                raise ValueError("Duplicate inline rule")
            if target == "[]GEOIP,CN" and (i != len(rulesets)-2 or policy == rulesets[-1][0]):
                raise ValueError("CN must immediately precede a distinct FINAL")
            inline_rule(target, policy)
            inline.add(target)
            continue
        if inline:
            raise ValueError("Remote provider after terminal exceptions")
        url = urlsplit(target)
        if "," in target or "#" in target or "@" in url.netloc:
            raise ValueError("Ambiguous remote rule URL")
        if url.scheme != "https" or not url.hostname or url.username or url.password or any(c.isspace() for c in target):
            raise ValueError("Invalid remote rule URL")

def parse_rule(line):
    policy, sep, target = line.removeprefix("ruleset=").partition(",")
    if not sep or not policy.strip() or not target.strip():
        raise ValueError("Malformed ruleset")
    return policy.strip(), target.strip()
