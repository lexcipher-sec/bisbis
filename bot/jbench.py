#!/usr/bin/env python3
"""Run `Bench bench` (lexcipher-java/Bench.java) under several variants, interleaved.

    jbench.py --classes DIR --variant default=v.json --variant main=v.json --variant pr=v.json \
              --rounds 3 --seconds 1 --out results/bench/java.json

A variant is {"java_opts": [...], "env": {...}}. One JVM per variant per round (warm-up is
inside Bench). Same output format as speed.py, so report.py draws both the same way.
"""
import argparse
import json
import os
import statistics
import subprocess
import sys


def run(v, classes, seconds):
    env = dict(os.environ, **v["env"])
    cmd = ["java", *v["java_opts"], "-cp", classes, "Bench", "bench", str(seconds)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=600)
    except subprocess.TimeoutExpired:
        return {}, "timeout"
    got = {}
    for ln in r.stdout.splitlines():
        if ln.startswith("RESULT "):
            label, _, val = ln[7:].rpartition("\t")
            got[label] = None if val == "refused" else float(val)
    return got, (r.stderr[-2000:] if r.returncode else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--classes", required=True)
    ap.add_argument("--variant", action="append", required=True)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--seconds", type=int, default=1)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    variants = []
    for s in a.variant:
        n, p = s.split("=", 1)
        with open(p) as f:
            variants.append((n, json.load(f)))
    samples, labels = {}, []
    order = list(range(len(variants)))
    for rnd in range(a.rounds):
        for i in order:
            name, v = variants[i]
            got, err = run(v, a.classes, a.seconds)
            if err:
                print(f"[jbench] {name}: {err}", file=sys.stderr)
            for label, ops in got.items():
                if label not in labels:
                    labels.append(label)
                if ops is not None:
                    samples.setdefault(label, {}).setdefault(name, []).append(ops)
            print(f"[jbench] round {rnd + 1} {name}: {len(got)} operations", file=sys.stderr)
        order = order[1:] + order[:1]
    names = [n for n, _ in variants]
    rows = []
    for label in labels:
        by = samples.get(label, {})
        med = {n: round(statistics.median(by[n]), 2) if by.get(n) else None for n in names}
        spread = {n: round((max(by[n]) - min(by[n])) / statistics.median(by[n]) * 100, 1)
                  if by.get(n) else None for n in names}
        rows.append({"metric": label, "values": med, "spread": spread})
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump({"suite": "bench", "kind": "bench", "name": "JCA operations (strict-dh3072 policy)",
                   "unit": "ops/s", "variants": names, "rounds": a.rounds, "seconds": a.seconds,
                   "rows": rows}, f, indent=1)


if __name__ == "__main__":
    main()
