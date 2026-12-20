"""Isolated real-Mihomo DNS family policy probe; synthetic DNS only."""
import ipaddress
import json
import os
import pathlib
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

from apple_tv_dns import NAMES, overlay
TARGET, ALIAS = NAMES
OTHER = "unrelated.example.test"
CHILD = "child." + TARGET
A, AAAA, CNAME = 1, 28, 5

def wire_name(name):
    return b"".join(bytes([len(x)]) + x.encode() for x in name.split(".")) + b"\0"

def read_name(data, off):
    labels = []
    for _ in range(128):
        n = data[off]
        if n == 0:
            return ".".join(labels), off + 1
        if n & 0xc0 == 0xc0:
            tail, _ = read_name(data, ((n & 0x3f) << 8) | data[off+1])
            return ".".join(labels + [tail]), off + 2
        labels.append(data[off+1:off+1+n].decode())
        off += 1+n
    raise ValueError("invalid name")

def rr(owner, kind, value):
    body = wire_name(value) if kind == CNAME else ipaddress.ip_address(value).packed
    return wire_name(owner) + struct.pack("!HHIH", kind, 1, 60, len(body)) + body

def mock_dns(sock, stop, only=None):
    sock.settimeout(0.2)
    while not stop.is_set():
        try:
            data, addr = sock.recvfrom(4096)
        except socket.timeout:
            continue
        name, off = read_name(data, 12)
        kind, _ = struct.unpack_from("!HH", data, off)
        question = data[12:off+4]
        records = []
        if name == TARGET:
            records.append(rr(TARGET, CNAME, ALIAS))
            owner = ALIAS
        else:
            owner = name
        if not (name == OTHER and kind == A) and kind in (A, AAAA) and (only is None or kind == only):
            records.append(rr(owner, kind, "192.0.2.10" if kind == A else "2001:db8::10"))
        reply = data[:2] + struct.pack("!HHHHH", 0x8180, 1, len(records), 0, 0) + question + b"".join(records)
        sock.sendto(reply, addr)

def ask(port, name, kind):
    ident = os.urandom(2)
    data = ident + struct.pack("!HHHHH", 0x0100, 1, 0, 0, 0) + wire_name(name) + struct.pack("!HH", kind, 1)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(1)
        s.sendto(data, ("127.0.0.1", port))
        response, _ = s.recvfrom(4096)
    assert response[:2] == ident
    _, flags, qd, an, _, _ = struct.unpack_from("!6H", response)
    assert flags & 15 == 0, (name, kind, flags)
    off = 12
    for _ in range(qd):
        _, off = read_name(response, off)
        off += 4
    result = []
    for _ in range(an):
        _, off = read_name(response, off)
        rtype, _, _, length = struct.unpack_from("!HHIH", response, off)
        off += 10
        if rtype in (A, AAAA):
            result.append(str(ipaddress.ip_address(response[off:off+length])))
        off += length
    return result

def check_fake_ip(binary, root, upstream_port, direct_port, follow, endpoint_port):
    folder = root / ("fake-" + str(follow))
    folder.mkdir()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as tmp:
        tmp.bind(("127.0.0.1", 0))
        dns_port = tmp.getsockname()[1]
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as tmp:
        tmp.bind(("127.0.0.1", 0))
        mixed_port = tmp.getsockname()[1]
    url = "udp://127.0.0.1:" + str(upstream_port)
    existing = {"epicgames-download1.akamaized.net": [url]}
    dns = {"enable": True, "listen": "127.0.0.1:" + str(dns_port),
           "ipv6": True, "enhanced-mode": "fake-ip", "fake-ip-range": "198.18.0.1/16",
           "nameserver": [url[6:], "127.0.0.1:" + str(direct_port)],
           "nameserver-policy": existing.copy()}
    original = json.dumps(dns)
    patch = overlay(dns)
    assert json.dumps(dns) == original
    assert set(patch) == {TARGET, ALIAS}
    for bad in ({"fallback":[url]}, {"direct-nameserver":[url]}, {"nameserver-policy":patch},
                {"nameserver":["system"]}, {"nameserver":[url+"#proxy"]}):
        try:
            overlay(dict(dns, **bad))
        except ValueError:
            continue
        raise AssertionError(bad)
    dns["nameserver-policy"].update(patch)
    if not follow:
        for name in patch:
            del dns["nameserver-policy"][name]
        assert json.dumps(dns) == original
    cfg = folder / "config.yaml"
    cfg.write_text(json.dumps({"ipv6": True, "log-level": "warning", "mixed-port": mixed_port,
                              "bind-address": "127.0.0.1", "allow-lan": False,
                              "dns": dns, "rules": ["MATCH,DIRECT"]}))
    run = subprocess.run([binary, "-t", "-d", str(folder), "-f", str(cfg)], capture_output=True, text=True, timeout=15)
    if run.returncode:
        raise RuntimeError(run.stdout + run.stderr)

    def connect(host):
        # Send literal fake IP to exercise metadata mapping, not only hostname proxying.
        with socket.create_connection(("127.0.0.1", mixed_port), timeout=5) as s:
            s.settimeout(5)
            authority = f"[{host}]:{endpoint_port}" if ":" in host else f"{host}:{endpoint_port}"
            s.sendall(f"CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n\r\n".encode())
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = s.recv(4096)
                if not chunk:
                    raise RuntimeError("CONNECT closed")
                buf += chunk
            header, _, rest = buf.partition(b"\r\n\r\n")
            assert b" 200 " in header.split(b"\r\n")[0], header
            s.sendall(b"GET / HTTP/1.0\r\n\r\n")
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                rest += chunk
            return rest

    with (folder / "core.log").open("wb") as log:
        proc = subprocess.Popen([binary, "-d", str(folder), "-f", str(cfg)], stdout=log, stderr=log)
        try:
            for _ in range(12):
                if proc.poll() is not None:
                    raise RuntimeError((folder / "core.log").read_text())
                try:
                    target_ip, = ask(dns_port, TARGET, A)
                    break
                except (TimeoutError, OSError):
                    pass
            else:
                raise RuntimeError("fake-IP listener unavailable")
            assert ipaddress.ip_address(target_ip) in ipaddress.ip_network("198.18.0.0/16"), target_ip
            other_ip, = ask(dns_port, OTHER, A)
            for name in (TARGET, ALIAS):
                mapped, = ask(dns_port, name, A)
                for _ in range(3):
                    assert ask(dns_port, name, A) == [mapped]
                    answer = connect(mapped)
                    assert (b"IPV4" in answer if follow else b"IPV" in answer)
            assert b"IPV6" in connect(other_ip), (follow, "other")
            assert b"IPV6" in connect("2001:db8::10"), (follow, "literal IPv6")
            print("OVERLAY=" + str(follow), "PASS target family, unrelated IPv6, literal IPv6 bypass")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

def run_endpoint(sock, family, stop):
    sock.settimeout(0.2)
    while not stop.is_set():
        try:
            conn, _ = sock.accept()
        except socket.timeout:
            continue
        with conn:
            conn.settimeout(3)
            try:
                conn.recv(4096)
                conn.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: 4\r\n\r\n" + family)
            except OSError:
                pass

def fake_ip_probe(binary, root, upstream_port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as direct, socket.socket(socket.AF_INET, socket.SOCK_STREAM) as v4, socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as v6:
        direct.bind(("127.0.0.1", 0))
        v4.bind(("192.0.2.10", 0))
        port = v4.getsockname()[1]
        v6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        v6.bind(("2001:db8::10", port))
        v4.listen()
        v6.listen()
        stop = threading.Event()
        threads = [threading.Thread(target=mock_dns, args=(direct, stop), daemon=True),
                   threading.Thread(target=run_endpoint, args=(v4, b"IPV4", stop), daemon=True),
                   threading.Thread(target=run_endpoint, args=(v6, b"IPV6", stop), daemon=True)]
        for t in threads:
            t.start()
        try:
            for follow in (True, False):
                check_fake_ip(binary, root, upstream_port, direct.getsockname()[1], follow, port)
        finally:
            stop.set()
            for t in threads:
                t.join(timeout=1)

def main():
    assert len(sys.argv) == 2
    binary = str(pathlib.Path(sys.argv[1]).resolve())
    with tempfile.TemporaryDirectory() as d, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        stop = threading.Event()
        t = threading.Thread(target=mock_dns, args=(sock, stop), daemon=True)
        t.start()
        try:
            fake_ip_probe(binary, pathlib.Path(d), sock.getsockname()[1])
        finally:
            stop.set()
            t.join(timeout=1)
    print("RESULT=PASS_SCOPED_DNS_REAL_MIHOMO; SYNTHETIC_ONLY; PRODUCTION_ACTION=NONE")

if __name__ == "__main__":
    main()
