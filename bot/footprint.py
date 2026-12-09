#!/usr/bin/env python3
"""Resource use per configuration: wall time, CPU time and peak memory (RSS), lower is better.

    footprint.py --variant default=v.json --variant main=v.json --variant pr=v.json \
                 --case "label=command ..." [--case ...] [--tls-server] \
                 --runs 5 --rounds 3 --name "..." --out results/bench/footprint.json

A variant is either a plain map of environment variables (OpenSSL) or
{"env": {...}, "java_opts": [...]} (Java); "{java}" in a command expands to
`java <java_opts>`, and "{java@N}" to the same with Java N ($JAVA_HOME_N_X64, as
actions/setup-java sets it); a case whose Java is not installed is left out. Each command is measured with wait4(): CPU = user + system of the
process and everything it waited for, RSS = its peak resident set.

--tls-server adds the server side of TLS: `openssl s_server` under the variant answers
300 full TLS 1.3 handshakes from a plain-OpenSSL client; its CPU and peak RSS are read
from /proc before it is stopped.
"""
import argparse
import json
import os
import re
import shlex
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time

TICK = os.sysconf("SC_CLK_TCK")


def load(path):
    with open(path) as f:
        v = json.load(f)
    if "env" in v:
        return v["env"], v.get("java_opts", [])
    return v, []


TIME = shutil.which("time", path="/usr/bin:/bin")


def java_bin(word):
    """The java for "{java}" or "{java@N}"; None if Java N is not installed; "" if not a java word."""
    if word == "{java}":
        return "java"
    m = re.fullmatch(r"\{java@(\d+)\}", word)
    if not m:
        return ""
    home = os.environ.get(f"JAVA_HOME_{m.group(1)}_X64")
    return os.path.join(home, "bin", "java") if home else None


def has_java(cmd):
    return all(java_bin(w) is not None for w in shlex.split(cmd))


def measure(cmd, env, jopts):
    """(wall ms, CPU ms, peak RSS MB) of one run, or None if it failed.

    Peak RSS goes through GNU time when it is installed: Linux carries the parent's peak RSS
    into the child at fork/exec (sig->maxrss), so a command started straight from this
    Python process never reports less than Python's own RSS (about 17 MB). GNU time is a
    small C program, so the RSS it reports for its child is the child's own.
    """
    argv = []
    for w in shlex.split(cmd):
        j = java_bin(w)
        argv += [j, *jopts] if j else [w]
    out = None
    if TIME:
        fd, out = tempfile.mkstemp(prefix="bisbis-time-")
        os.close(fd)
        argv = [TIME, "-q", "-f", "%M", "-o", out, *argv]
    t0 = time.monotonic()
    p = subprocess.Popen(argv, env=dict(os.environ, **env), stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    _, status, ru = os.wait4(p.pid, 0)
    wall = time.monotonic() - t0
    rss = ru.ru_maxrss / 1024
    if out:
        try:
            with open(out) as f:
                rss = int(f.read().split()[-1]) / 1024
        except (OSError, ValueError, IndexError):
            pass
        os.unlink(out)
    if os.waitstatus_to_exitcode(status) != 0:
        return None
    return wall * 1000, (ru.ru_utime + ru.ru_stime) * 1000, rss


def tls_server(env, files, n=300):
    e = dict(os.environ, **env)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = subprocess.Popen(["openssl", "s_server", "-accept", str(port), "-key", f"{files}/k.pem",
                            "-cert", f"{files}/c.pem", "-tls1_3", "-www", "-quiet"], env=e,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.05)
        plain = dict(os.environ, OPENSSL_CONF="/dev/null")
        t0 = time.monotonic()
        for _ in range(n):
            # -brief, not -quiet: -quiet implies -ign_eof and the client would never leave.
            subprocess.run(["openssl", "s_client", "-connect", f"127.0.0.1:{port}", "-tls1_3",
                            "-brief"], input=b"", env=plain, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30)
        wall = time.monotonic() - t0
        with open(f"/proc/{srv.pid}/stat") as f:
            st = f.read()
        fl = st[st.rindex(")") + 2:].split()
        cpu = (int(fl[11]) + int(fl[12])) / TICK * 1000
        with open(f"/proc/{srv.pid}/status") as f:
            hwm = next(int(l.split()[1]) for l in f if l.startswith("VmHWM:"))
        return wall * 1000, cpu, hwm / 1024
    except (OSError, subprocess.TimeoutExpired, StopIteration):
        return None
    finally:
        srv.kill()
        srv.wait()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", action="append", required=True)
    ap.add_argument("--case", action="append", default=[])
    ap.add_argument("--tls-server", action="store_true")
    ap.add_argument("--runs", type=int, default=5, help="runs per case per round")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--name", default="resource use")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    variants = []
    for s in a.variant:
        n, p = s.split("=", 1)
        variants.append((n, *load(p)))
    cases = [c.split("=", 1) for c in a.case]
    for label, cmd in cases:
        if not has_java(cmd):
            print(f"[footprint] {label}: its Java is not installed, left out", file=sys.stderr)
    cases = [c for c in cases if has_java(c[1])]
    files = None
    if a.tls_server:
        files = tempfile.mkdtemp(prefix="bisbis-fp-")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
                        "ec_paramgen_curve:P-256", "-nodes", "-subj", "/CN=fp", "-days", "1",
                        "-keyout", f"{files}/k.pem", "-out", f"{files}/c.pem"],
                       env=dict(os.environ, OPENSSL_CONF="/dev/null"), capture_output=True)
        cases.append(("s_server: 300 TLS 1.3 handshakes", None))

    samples = {}   # (label, what) -> variant -> [values]
    labels = []
    order = list(range(len(variants)))
    for rnd in range(a.rounds):
        for label, cmd in cases:
            for i in order:
                name, env, jopts = variants[i]
                runs = 1 if cmd is None else a.runs
                for _ in range(runs):
                    m = tls_server(env, files) if cmd is None else measure(cmd, env, jopts)
                    for what, val in zip(("wall ms", "CPU ms", "peak RSS MB"), m or (None,) * 3):
                        key = f"{label}: {what}"
                        if key not in labels:
                            labels.append(key)
                        if val is not None:
                            samples.setdefault(key, {}).setdefault(name, []).append(val)
                print(f"[footprint] round {rnd + 1} {label:40} {name:8} "
                      + ("refused / failed" if m is None else
                         f"{m[0]:.0f} ms wall, {m[1]:.0f} ms CPU, {m[2]:.1f} MB"), file=sys.stderr)
        order = order[1:] + order[:1]
    names = [v[0] for v in variants]
    rows = []
    for key in labels:
        by = samples.get(key, {})
        rows.append({
            "metric": key,
            "values": {n: round(statistics.median(by[n]), 2) if by.get(n) else None for n in names},
            "spread": {n: round((max(by[n]) - min(by[n])) / statistics.median(by[n]) * 100, 1)
                       if by.get(n) and statistics.median(by[n]) else None for n in names}})
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump({"suite": "bench", "kind": "bench", "name": a.name, "unit": "ms / MB",
                   "higher_is_better": False, "variants": names, "rounds": a.rounds,
                   "seconds": None, "rows": rows}, f, indent=1)


if __name__ == "__main__":
    main()
