#!/usr/bin/env python3
"""Parse a pull request comment addressed to the bot.

    command.py "<comment body>"    -> JSON on stdout: {"suites": [...], "rounds": N, "help": bool}

Grammar (first line that starts with @bisbis; case-insensitive):
    @bisbis <suite> [<suite> ...] [rounds=N]
    suites: tests, cpu, leaks, bench, flame, all, help
`all` = every suite. Unknown words are reported back instead of being ignored.
"""
import json
import re
import sys

NAME = "bisbis"
SUITES = ["tests", "cpu", "leaks", "bench", "flame"]
ALIASES = {"test": "tests", "loop": "cpu", "loops": "cpu", "leak": "leaks", "memory": "leaks",
           "benchmark": "bench", "benchmarks": "bench", "perf": "bench", "flamegraph": "flame",
           "profile": "flame"}

HELP = f"""**@{NAME}** commands (on a pull request; members of the organization only):

| Command | What runs |
|---|---|
| `@{NAME} tests` | the repository's test suites, each under a watchdog (loops, hangs, CPU, memory) |
| `@{NAME} cpu` | parallel stress of the hot paths: finds livelocks, deadlocks and CPU spinning |
| `@{NAME} leaks` | valgrind / NMT leak checks |
| `@{NAME} bench` | benchmarks: default (no lexcipher) vs main vs this PR, with charts |
| `@{NAME} flame` | CPU flamegraphs of the PR under load |
| `@{NAME} all` | everything above |

Options: `rounds=N` (benchmark rounds, 1 to 9, default 3). Several suites at once: `@{NAME} bench flame`.
"""


def parse(body):
    for line in body.splitlines():
        m = re.match(rf"\s*@{NAME}\b(.*)", line, re.I)
        if not m:
            continue
        words = m.group(1).lower().replace(",", " ").split()
        suites, unknown, rounds, want_help = [], [], 3, False
        for w in words:
            if w.startswith("rounds="):
                try:
                    rounds = max(1, min(9, int(w.split("=", 1)[1])))
                except ValueError:
                    unknown.append(w)
                continue
            w = ALIASES.get(w, w)
            if w == "all":
                suites += SUITES
            elif w in SUITES:
                suites.append(w)
            elif w == "help":
                want_help = True
            else:
                unknown.append(w)
        suites = [s for s in SUITES if s in suites]       # canonical order, no duplicates
        if not suites and not unknown:
            want_help = True
        return {"addressed": True, "suites": suites, "rounds": rounds, "help": want_help,
                "unknown": unknown, "text": " ".join(words)}
    return {"addressed": False, "suites": [], "rounds": 3, "help": False, "unknown": [], "text": ""}


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--help-text":
        print(HELP)
    else:
        print(json.dumps(parse(sys.argv[1] if len(sys.argv) > 1 else sys.stdin.read())))
