#!/usr/bin/env python3
"""Benchmark `openssl speed` under several configurations and write one JSON table.

    speed.py --variant default=env/default.json --variant main=env/main.json \
             --variant pr=env/pr.json --rounds 3 --seconds 1 --out results/bench.json

Each variant is a JSON object of environment variables (OPENSSL_CONF and the LEXCIPHER_*
variables). Rounds are interleaved and the variant order rotates every round, so drift of
a shared CI machine (thermal, noisy neighbours) hits every variant alike; the median of the
rounds is reported. `default` is OpenSSL with its default provider and no lexcipher.
"""
import argparse
import json
import os
import re
import socket
import statistics
import subprocess
import sys
import tempfile
import time

# (label, speed arguments). Small buffers show the per-call cost of the provider layer,
# large ones the throughput. Public-key rows cover keygen-free hot paths.
CASES = [
    ("SHA-256 64 B", ["-bytes", "64", "sha256"]),
    ("SHA-256 16 KiB", ["-bytes", "16384", "sha256"]),
    ("SHA-512 16 KiB", ["-bytes", "16384", "sha512"]),
    ("HMAC-SHA-256 1 KiB", ["-bytes", "1024", "-hmac", "sha256"]),
    ("AES-128-GCM 64 B", ["-bytes", "64", "-evp", "aes-128-gcm"]),
    ("AES-256-GCM 16 KiB", ["-bytes", "16384", "-evp", "aes-256-gcm"]),
    ("ChaCha20-Poly1305 16 KiB", ["-bytes", "16384", "-evp", "chacha20-poly1305"]),
    ("ECDSA P-256", ["ecdsap256"]),
    ("ECDSA P-384", ["ecdsap384"]),
    ("ECDH P-384", ["ecdhp384"]),
    ("X25519", ["ecdhx25519"]),
    ("Ed25519", ["ed25519"]),
    ("RSA-3072", ["rsa3072"]),
    ("ML-KEM-768", ["ML-KEM-768"]),
    ("ML-DSA-65", ["ML-DSA-65"]),
    ("TLS 1.3 handshake", ["@tls"]),
    ("HMAC-SHA-256 1 KiB x 1 thread", ["@mt", "1"]),
    ("HMAC-SHA-256 1 KiB x all-core threads", ["@mt", "nproc"]),
]


def mt_binary():
    """Compile bot/mt.c once (needs gcc and the OpenSSL headers), or None."""
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mt.c")
    out = os.path.join(tempfile.mkdtemp(prefix="bisbis-mt-"), "mt")
    r = subprocess.run(["gcc", "-O2", "-o", out, src, "-lcrypto", "-lpthread"],
                       capture_output=True, text=True)
    if r.returncode:
        print(f"[bench] mt.c did not build: {r.stderr[-300:]}", file=sys.stderr)
        return None
    return out


def run_mt(env, threads, seconds, binary):
    """Ops/s of HMAC in `threads` threads of one process (lock contention in the provider)."""
    if not binary:
        return {}
    n = str(os.cpu_count() or 1) if threads == "nproc" else threads
    e = dict(os.environ)
    e.update(env)
    try:
        r = subprocess.run([binary, n, str(max(seconds, 2))], capture_output=True, text=True,
                           env=e, timeout=60 + seconds)
        return {"": float(r.stdout.split()[1])} if r.returncode == 0 else {}
    except (subprocess.TimeoutExpired, IndexError, ValueError):
        return {}


def tls_files():
    """An EC P-256 key and certificate, made once with plain OpenSSL."""
    d = tempfile.mkdtemp(prefix="bisbis-tls-")
    e = dict(os.environ, OPENSSL_CONF="/dev/null")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
                    "ec_paramgen_curve:P-256", "-nodes", "-subj", "/CN=bench", "-days", "1",
                    "-keyout", f"{d}/k.pem", "-out", f"{d}/c.pem"], env=e, capture_output=True)
    return d


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run_tls(env, seconds, files):
    """Full TLS 1.3 handshakes per second, server and client both under the variant."""
    e = dict(os.environ)
    e.update(env)
    port = free_port()
    srv = subprocess.Popen(["openssl", "s_server", "-accept", str(port), "-key", f"{files}/k.pem",
                            "-cert", f"{files}/c.pem", "-tls1_3", "-www", "-quiet"],
                           env=e, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.05)
        r = subprocess.run(["openssl", "s_time", "-connect", f"127.0.0.1:{port}", "-new",
                            "-time", str(max(seconds, 2)), "-www", "/"],
                           env=e, capture_output=True, text=True, timeout=60 + seconds)
        m = re.search(r"(\d+) connections in ([\d.]+)s", r.stdout)
        return {"TLS 1.3 handshake": int(m.group(1)) / float(m.group(2))} if m else {}
    except subprocess.TimeoutExpired:
        return {}
    finally:
        srv.kill()
        srv.wait()


def parse(out, label):
    """openssl speed -mr output -> {metric: ops/s}."""
    res = {}
    what = None
    for ln in out.splitlines():
        f = ln.split(":")
        if ln.startswith("+DT:"):          # +DT:<alg>:<secs>:<bytes>
            what = label
        elif ln.startswith("+DTP:"):
            # +DTP:3072:private:rsa sign:1 (classic) or +DTP:ML-KEM-768:encaps:1 (KEM/sig)
            # +DTP:256:sign:ecdsa:1 -> "sign"; +DTP:3072:private:rsa sign:1 -> "rsa sign"
            op = f[3] if len(f) >= 5 and " " in f[3] else f[2]
            what = f"{label} {op}".strip()
        elif ln.startswith("+R") and what:  # +R<n>:<count>:<...>:<secs>
            try:
                count, secs = float(f[1]), float(f[-1])
            except ValueError:
                continue
            if secs > 0:
                res.setdefault(what, count / secs)   # first occurrence (keygen repeats)
            what = None
    return res


def run_case(env, args, seconds):
    e = dict(os.environ)
    e.update(env)
    try:
        r = subprocess.run(["openssl", "speed", "-mr", "-seconds", str(seconds), *args],
                           capture_output=True, text=True, env=e, timeout=120 + 20 * seconds)
        return r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", action="append", required=True, help="name=env.json")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--seconds", type=int, default=1)
    ap.add_argument("--only", help="labels to run, separated by ; (default: all)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    variants = []
    for v in a.variant:
        name, path = v.split("=", 1)
        with open(path) as f:
            variants.append((name, json.load(f)))
    cases = [c for c in CASES if not a.only or c[0] in a.only.split(";")]

    samples = {}   # metric -> variant -> [ops/s]
    order = list(range(len(variants)))
    files = None
    mt = False
    for rnd in range(a.rounds):
        for label, args in cases:
            for i in order:
                name, env = variants[i]
                if args[0] == "@mt":
                    if mt is False:
                        mt = mt_binary()
                    got = {label: v for v in run_mt(env, args[1], a.seconds, mt).values()}
                elif args == ["@tls"]:
                    files = files or tls_files()
                    got = run_tls(env, a.seconds, files)
                else:
                    got = parse(run_case(env, args, a.seconds), label)
                for metric, ops in got.items():
                    samples.setdefault(metric, {}).setdefault(name, []).append(ops)
                print(f"[bench] round {rnd + 1} {label:26} {name:8} "
                      + ", ".join(f"{m.removeprefix(label).strip() or 'ops'}={v:,.0f}/s"
                                  for m, v in got.items()), file=sys.stderr)
        order = order[1:] + order[:1]

    names = [n for n, _ in variants]
    rows = []
    for metric, by in samples.items():
        rows.append({"metric": metric,
                     "values": {n: round(statistics.median(by[n]), 2) if by.get(n) else None
                                for n in names},
                     "spread": {n: round((max(by[n]) - min(by[n])) / statistics.median(by[n]) * 100, 1)
                                if by.get(n) and statistics.median(by[n]) else None for n in names}})
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump({"suite": "bench", "kind": "bench", "name": "openssl speed", "unit": "ops/s",
                   "higher_is_better": True, "variants": names, "rounds": a.rounds,
                   "seconds": a.seconds, "rows": rows}, f, indent=1)


if __name__ == "__main__":
    main()
