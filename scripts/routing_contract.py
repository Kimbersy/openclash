"""Shared fail-closed source rule contract. No client-specific routing defaults."""
from urllib.parse import urlsplit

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
    for policy, target in rulesets:
        if policy not in names:
            raise ValueError("Unknown rule policy: " + policy)
        if target == "[]FINAL":
            continue
        if target.startswith("[]"):
            raise ValueError("Unsupported inline rule: " + target)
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
