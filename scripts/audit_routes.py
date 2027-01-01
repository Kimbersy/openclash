"""Compare previously fetched public resources without contacting subscriptions.

Run from repository root. Cache files are named sha256(URL UTF-8).
Optional --fetch populates a new cache from the three public repositories only.
"""
from pathlib import Path
from collections import Counter, defaultdict
from hashlib import sha256
from ipaddress import ip_network
import json
import sys
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler
import yaml
import generate_shadowrocket as sr


def audit(cache, fetch=False):
    if fetch:
        cache.mkdir()
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None
    opener = build_opener(NoRedirect)
    digests = {}
    aliases = Counter()
    def read(url, bare=False, ios=False):
        file = cache / sha256(url.encode()).hexdigest()
        if fetch and url not in digests:
            parsed = urlsplit(url)
            if (parsed.scheme != "https" or parsed.netloc != "raw.githubusercontent.com"
                    or parsed.query or parsed.fragment or ".." in parsed.path
                    or not parsed.path.lower().startswith(("/kimbersy/openclash/",
                         "/blackmatrix7/ios_rule_script/", "/liandu2024/clash/"))):
                raise ValueError("Unexpected resource origin")
            with opener.open(url, timeout=25) as response:
                file.write_bytes(response.read())
        data = file.read_bytes()
        digests[url] = sha256(data).hexdigest()
        result = []
        for line in data.decode("utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith(("#", ";", "//")):
                continue
            if bare:
                if "," in line:
                    raise ValueError("typed rule in DOMAIN-SET")
                kind = "DOMAIN-SUFFIX" if line.startswith(".") else "DOMAIN"
                line = kind + "," + line.lstrip(".")
            kind, value, *flags = line.split(",")
            if kind not in {"DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-KEYWORD",
                            "IP-CIDR", "IP-CIDR6", "PROCESS-NAME", "USER-AGENT", "IP-ASN", "DOMAIN-REGEX"}:
                raise ValueError("unsupported resource type " + kind)
            if not value or flags not in ([], ["no-resolve"]):
                raise ValueError("invalid value or modifiers in " + kind)
            if kind in ("DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-KEYWORD"):
                value = value.lower()
            if kind.startswith("IP-CIDR"):
                net = ip_network(value, strict=False)
                if net.version == 6 and kind == "IP-CIDR" and ios:
                    aliases[url.split("/")[-1]] += 1
                    kind = "IP-CIDR6"
                if (net.version == 6) != (kind == "IP-CIDR6"):
                    raise ValueError("address type mismatch")
                value = str(net)
            result.append((kind, value, *flags))
        if not result:
            raise ValueError("empty resource")
        return result

    rules, groups = sr.parse_ini(Path("Clash-Li.ini"))
    sr.validate_rules(rules, groups)
    android = yaml.safe_load(Path("generated/Clash-Meta-Android.template.yaml").read_text(encoding="utf8"))
    expected = []
    remote = [(p, u) for p, u in rules if not u.startswith("[]")]
    inline = rules[len(remote):-1]
    for rule in android["rules"][:len(remote)]:
        tag, key, dest = rule.split(",")
        provider = android["rule-providers"][key]
        if (tag, provider["behavior"], provider["format"]) != ("RULE-SET", "classical", "text"):
            raise ValueError("Android provider mismatch")
        expected.append((dest, provider["url"]))
    tail = [sr.inline_rule(u, p) for p, u in inline] + ["MATCH," + rules[-1][0]]
    if expected != remote or android["rules"][len(remote):] != tail:
        raise ValueError("Android precedence mismatch")
    ios = Path("generated/Shadowrocket.conf").read_text(encoding="utf8").split("[Rule]")[1].split("\n[")[0]
    entries = [l for l in ios.splitlines() if l.strip() and not l.startswith(("#", ";"))]
    prior = defaultdict(list)
    keywords = {}
    networks = []
    report = []
    for i, (policy, url) in enumerate(expected, 1):
        source = read(url)
        native = []
        for item in sr.shadowrocket_ruleset_entries(url, policy):
            if entries.pop(0) != item:
                raise ValueError("Shadowrocket precedence mismatch")
            kind, link, _ = item.split(",")
            native.extend(read(link, kind == "DOMAIN-SET", True))
        a, b = Counter(source), Counter(native)
        hits = Counter()
        for row in a:
            kind, value, *_ = row
            matches = prior[kind, value].copy()
            if kind in ("DOMAIN", "DOMAIN-SUFFIX"):
                labels = value.split(".")
                for j in range(len(labels)):
                    matches.extend(prior["DOMAIN-SUFFIX", ".".join(labels[j:])])
                matches.extend(h for (_, k), hs in keywords.items() if k in value for h in hs)
            if kind.startswith("IP-CIDR"):
                net = ip_network(value)
                matches.extend(h for n, h in networks if n.version == net.version and net.subnet_of(n))
            if matches:
                pos, old = min(matches)
                hits[str(pos) + (" same" if old == policy else " different")] += 1
        for kind, value, *_ in a:
            prior[kind, value].append((i, policy))
            if kind.startswith("IP-CIDR"):
                networks.append((ip_network(value), (i, policy)))
        keywords = {k:v for k,v in prior.items() if k[0]=="DOMAIN-KEYWORD" and v}
        report.append(dict(id=i, name=url.split("/")[-1], rows=len(source),
                           types=dict(Counter(row[0] for row in source)),
                           duplicates=len(source)-len(a), first=dict(hits),
                           missing=dict(Counter(r[0] for r in (a-b).elements())),
                           extra=dict(Counter(r[0] for r in (b-a).elements()))))
    if entries != [sr.inline_rule(u, p, ios=True) for p, u in inline] + ["FINAL," + rules[-1][0]]:
        raise ValueError("unexpected terminal rules")
    print(json.dumps(dict(resources=digests, ipv6_aliases=aliases, audit=report), indent=2))
    if any(r["missing"] or r["extra"] for r in report):
        raise SystemExit(1)


if __name__ == "__main__":
    audit(Path(sys.argv[1]), "--fetch" in sys.argv[2:])
