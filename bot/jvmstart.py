#!/usr/bin/env python3
"""What a Java agent adds to JVM start-up, counted rather than timed (lower is better).

    jvmstart.py --variant default=v.json --variant main=v.json --variant pr=v.json \
                --case "label=command ..." [--case ...] --runs 3 --out results/bench/jvm.json

Per case and variant: classes loaded (-Xlog:class+load), methods JIT-compiled
(-XX:+PrintCompilation) and, when the agent logs it (-Dlexcipher.log=true), the time the
agent says it took to install. Counts barely vary between runs, so a change in them is
visible where wall time is noisy: they show where start-up time goes (an instrumentation
library's own classes, and the JIT compiling them).

A variant is {"env": {...}, "java_opts": [...]}; "{java}" and "{java@N}" in a command
expand as in footprint.py. Java 8 has no -Xlog: its classes are counted with -verbose:class.
"""
import argparse
import json
import os
import re
import shlex
import statistics
import subprocess
import sys

from footprint import has_java, java_bin

INSTALLED = re.compile(r"installed in (\d+) ms")


def load(path):
    with open(path) as f:
        v = json.load(f)
    return v.get("env", {}), v.get("java_opts", [])


def run(cmd, env, jopts, extra):
    argv = []
    for w in shlex.split(cmd):
        j = java_bin(w)
        argv += [j, *extra, *jopts] if j else [w]
    p = subprocess.run(argv, env=dict(os.environ, **env), capture_output=True, text=True,
                       timeout=600)
    return p.returncode, p.stdout, p.stderr


def counts(cmd, env, jopts):
    """(classes loaded, JIT compilations, agent install ms or None), or None if it failed."""
    rc, out, _ = run(cmd, env, jopts, ["-Xlog:class+load=info:stdout"])
    if rc == 0:
        classes = sum(1 for l in out.splitlines() if "class,load" in l)
    else:  # Java 8
        rc, out, _ = run(cmd, env, jopts, ["-verbose:class"])
        if rc != 0:
            return None
        classes = sum(1 for l in out.splitlines() if l.startswith("[Loaded "))
    rc, out, _ = run(cmd, env, jopts, ["-XX:+UnlockDiagnosticVMOptions", "-XX:+PrintCompilation"])
    if rc != 0:
        return None
    # PrintCompilation lines start with a timestamp column; the program's own output does not.
    jit = sum(1 for l in out.splitlines() if re.match(r"\s*\d+\s+\d+\s", l))
    installed = None
    if jopts:
        rc, out, err = run(cmd, env, jopts, ["-Dlexcipher.log=true"])
        m = INSTALLED.search(err + out)
        installed = int(m.group(1)) if m else None
    return classes, jit, installed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", action="append", required=True)
    ap.add_argument("--case", action="append", required=True)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--name", default="JVM start-up")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    variants = []
    for s in a.variant:
        n, p = s.split("=", 1)
        variants.append((n, *load(p)))
    cases = [c for c in (c.split("=", 1) for c in a.case) if has_java(c[1])]
    samples, labels = {}, []
    for r in range(a.runs):
        for label, cmd in cases:
            for name, env, jopts in variants:
                m = counts(cmd, env, jopts)
                for what, val in zip(("classes loaded", "JIT compilations", "agent install ms"),
                                     m or (None,) * 3):
                    key = f"{label}: {what}"
                    if what == "agent install ms" and not any(v[2] for v in variants):
                        continue
                    if key not in labels:
                        labels.append(key)
                    if val is not None:
                        samples.setdefault(key, {}).setdefault(name, []).append(val)
                print(f"[jvmstart] run {r + 1} {label:32} {name:8} "
                      + ("failed" if m is None else f"{m[0]} classes, {m[1]} JIT, install {m[2]} ms"),
                      file=sys.stderr)
    names = [v[0] for v in variants]
    rows = []
    for key in labels:
        by = samples.get(key, {})
        if not any(by.get(n) for n in names):
            continue
        rows.append({
            "metric": key,
            "values": {n: round(statistics.median(by[n]), 1) if by.get(n) else None for n in names},
            "spread": {n: round((max(by[n]) - min(by[n])) / statistics.median(by[n]) * 100, 1)
                       if by.get(n) and statistics.median(by[n]) else None for n in names}})
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump({"suite": "bench", "kind": "bench", "name": a.name, "unit": "counts / ms",
                   "higher_is_better": False, "variants": names, "rounds": a.runs,
                   "seconds": None, "rows": rows}, f, indent=1)


if __name__ == "__main__":
    main()
