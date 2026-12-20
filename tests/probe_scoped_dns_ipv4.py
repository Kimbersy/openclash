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

TARGET = "video.example.test"
ALIAS = "edge.example.test"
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
    return wire_name(owner) + struct.pack("!HHIH", kind, 1, 0, len(body)) + body

def mock_dns(sock, stop):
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
        if kind in (A, AAAA):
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

def check(binary, root, upstream_port, scoped):
    folder = root / ("scoped" if scoped else "base-" + str(time.monotonic_ns()))
    folder.mkdir()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as tmp:
        tmp.bind(("127.0.0.1", 0))
        port = tmp.getsockname()[1]
    url = "udp://127.0.0.1:" + str(upstream_port)
    dns = {"enable": True, "listen": "127.0.0.1:" + str(port), "ipv6": True,
           "enhanced-mode": "redir-host", "nameserver": [url], "default-nameserver": [url]}
    if scoped:
        dns["nameserver-policy"] = {name: [url + "#disable-ipv6=true"] for name in (TARGET, ALIAS)}
    config = {"ipv6": True, "log-level": "warning", "dns": dns, "rules": ["MATCH,DIRECT"]}
    cfg = folder / "config.yaml"
    cfg.write_text(json.dumps(config))
    run = subprocess.run([binary, "-t", "-d", str(folder), "-f", str(cfg)], capture_output=True, text=True, timeout=15)
    if run.returncode:
        raise RuntimeError(run.stdout + run.stderr)
    with (folder / "core.log").open("wb") as log:
        proc = subprocess.Popen([binary, "-d", str(folder), "-f", str(cfg)], stdout=log, stderr=log)
        try:
            for _ in range(12):
                if proc.poll() is not None:
                    raise RuntimeError((folder / "core.log").read_text())
                try:
                    if ask(port, OTHER, A) == ["192.0.2.10"]:
                        break
                except (TimeoutError, OSError):
                    pass
            else:
                raise RuntimeError("DNS listener unavailable")
            for name in (TARGET, ALIAS, OTHER, CHILD):
                v4 = ask(port, name, A)
                v6 = ask(port, name, AAAA)
                assert v4 == ["192.0.2.10"], (name, A, v4)
                expected = [] if scoped and name in (TARGET, ALIAS) else ["2001:db8::10"]
                assert v6 == expected, (name, AAAA, v6, expected)
            print("SCOPED" if scoped else "BASELINE_OR_ROLLBACK", "PASS A/AAAA exact names, CNAME, unrelated, subdomain")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

def main():
    assert len(sys.argv) == 2
    binary = str(pathlib.Path(sys.argv[1]).resolve())
    with tempfile.TemporaryDirectory() as d, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        stop = threading.Event()
        t = threading.Thread(target=mock_dns, args=(sock, stop), daemon=True)
        t.start()
        try:
            for scoped in (False, True, False):
                check(binary, pathlib.Path(d), sock.getsockname()[1], scoped)
        finally:
            stop.set()
            t.join(timeout=1)
    print("RESULT=PASS_SCOPED_DNS_REAL_MIHOMO; SYNTHETIC_ONLY; PRODUCTION_ACTION=NONE")

if __name__ == "__main__":
    main()
