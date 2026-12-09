#!/usr/bin/env python3
"""Folded stacks -> flamegraph SVG + PNG thumbnail + a JSON summary for the report.

    flame.py --name "openssl speed (PR)" --folded x.folded --out results/flame/x

`--folded` is the "a;b;c count" format (inferno-collapse-perf, async-profiler -o collapsed).
Writes <out>.svg (inferno-flamegraph), <out>.png (rsvg-convert, 1200 px wide) and
<out>.json: samples, the share of samples with a lexcipher frame, the hottest functions by
self time. A frame counts as lexcipher when its name contains --match (default "lexcipher").
"""
import argparse
import collections
import json
import os
import shutil
import subprocess


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--folded", required=True)
    ap.add_argument("--out", required=True, help="path without extension")
    ap.add_argument("--match", default="lexcipher")
    ap.add_argument("--title", default=None)
    a = ap.parse_args()

    total = 0
    ours = 0
    self_t = collections.Counter()
    with open(a.folded) as f:
        for ln in f:
            stack, _, n = ln.rstrip("\n").rpartition(" ")
            if not stack or not n.isdigit():
                continue
            n = int(n)
            total += n
            frames = stack.split(";")
            self_t[frames[-1]] += n
            if any(a.match in fr.lower() for fr in frames):
                ours += n
    base = os.path.basename(a.out)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    svg = png = None
    tool = shutil.which("inferno-flamegraph")
    if tool and total:
        with open(a.folded) as fin, open(a.out + ".svg", "w") as fout:
            r = subprocess.run([tool, "--title", a.title or a.name, "--width", "1600",
                                "--colors", "rust", "--hash"], stdin=fin, stdout=fout)
        if r.returncode == 0:
            svg = base + ".svg"
            if shutil.which("rsvg-convert"):
                r = subprocess.run(["rsvg-convert", "-w", "1200", "-b", "white",
                                    a.out + ".svg", "-o", a.out + ".png"])
                if r.returncode == 0:
                    png = base + ".png"
    summary = {
        "kind": "flame", "suite": "flame", "name": a.name, "samples": total,
        "lexcipher_pct": round(ours / total * 100, 2) if total else 0,
        "top": [(fn, round(c / total * 100, 2)) for fn, c in self_t.most_common(20)] if total else [],
        "svg": svg, "png": png,
    }
    with open(a.out + ".json", "w") as f:
        json.dump(summary, f, indent=1)


if __name__ == "__main__":
    main()
