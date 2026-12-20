"""Offline, opt-in Apple TV DNS overlay. Read a DNS mapping as JSON on stdin.
Print ONLY two entries to merge under dns.nameserver-policy, never a replacement
for the whole map. Keep the result private. Remove both entries to roll back.
No router access. Requires a fresh DNS cache for deterministic verification.
This filters AAAA, with no IPv6 fallback for the two names. It cannot affect
literal IPs or remote proxy resolution. Never apply to other clients implicitly.
"""
import ipaddress
import json
import sys

NAMES = ("vod-ap-aoc.tv.apple.com", "hls-svod-aoc-ve.itunes.g.aaplimg.com")


def overlay(dns):
    if (dns.get("enable") is not True or dns.get("ipv6") is not True
            or dns.get("enhanced-mode") != "fake-ip" or dns.get("respect-rules", False) is not False
            or any(dns.get(k) for k in ("direct-nameserver", "fallback"))):
        raise ValueError("unsupported resolver path")
    policy = dns.get("nameserver-policy", {})
    if not isinstance(policy, dict) or any(
        not isinstance(key, str) or key.lower().rstrip(".") != "epicgames-download1.akamaized.net"
        for key in policy
    ):
        raise ValueError("review existing policy before merging")
    servers = dns.get("nameserver")
    if not isinstance(servers, list) or not servers:
        raise ValueError("missing upstreams")
    urls = []
    for server in servers:
        if not isinstance(server, str):
            raise ValueError("plain IPv4 UDP resolvers required")
        host, sep, port = server.partition(":")
        try:
            ipaddress.IPv4Address(host)
            if sep and (not port.isascii() or not port.isdecimal() or not 0 < int(port) <= 65535):
                raise ValueError
        except ValueError:
            raise ValueError("plain IPv4 UDP resolvers required") from None
        urls.append("udp://" + server + "#disable-ipv6=true")
    return {name: urls.copy() for name in NAMES}


if __name__ == "__main__":
    print(json.dumps(overlay(json.load(sys.stdin)), indent=2))
