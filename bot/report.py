#!/usr/bin/env python3
"""Turn a results directory into the pull request comment (GitHub Markdown).

    report.py RESULTS_DIR > comment.md

Reads every *.json the suites wrote:
- watch.py results (suite tests / cpu / leaks): one row per script,
- bench tables (kind "bench"): variants side by side, charts as Mermaid,
- flame results (kind "flame"): thumbnail, link and the hottest frames.

Environment (all optional): BISBIS_COMMAND, BISBIS_REPO, BISBIS_HEAD, BISBIS_BASE,
BISBIS_RUN_URL, BISBIS_PAGES (base URL where the flamegraphs were published),
BISBIS_AVATAR, BISBIS_SLOWER (percent, default 10).
"""
import glob
import json
import os
import sys

MARKER = "<!-- bisbis:report -->"
AVATAR = os.environ.get(
    "BISBIS_AVATAR",
    "https://raw.githubusercontent.com/lexcipher-sec/bisbis/main/assets/bisbis-128.png")
ICON = {"pass": "✅", "fail": "❌", "loop": "🔁", "hang": "⏸️", "timeout": "⏱️", "missing": "❔"}
SLOWER = float(os.environ.get("BISBIS_SLOWER", "10"))


def load(d):
    out = []
    for p in sorted(glob.glob(os.path.join(d, "**", "*.json"), recursive=True)):
        try:
            with open(p) as f:
                j = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(j, dict) and ("status" in j or j.get("kind") in ("bench", "flame")):
            j["_dir"] = os.path.dirname(p)
            out.append(j)
    return out


def fmt_n(v):
    if v is None:
        return "refused / n/a"
    if v >= 100:
        return f"{v:,.0f}"
    return f"{v:,.2f}"


def code(text, lang=""):
    text = text.replace("```", "ˋˋˋ")
    return f"\n```{lang}\n{text}\n```\n"


def watch_section(title, rows):
    if not rows:
        return []
    out = [f"### {title}", "",
           "| | Script | Passed | Failed | Skipped | Wall | CPU | CPU / wall | Peak RSS |",
           "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        out.append(f"| {ICON.get(r['status'], '❔')} | `{r['name']}` | {r['passed']} | {r['failed']} | "
                   f"{r['skipped']} | {r['wall_s']:.0f} s | {r['cpu_s']:.0f} s | {r['cpu_ratio']:.2f} | "
                   f"{r['peak_rss_mb']:.0f} MB |")
    for r in rows:
        if r["status"] == "pass":
            continue
        out += ["", f"<details><summary>{ICON.get(r['status'])} <b>{r['name']}</b>: {r['status']}"
                f"{' — ' + r['why'] if r.get('why') else ''} (exit {r['rc']})</summary>", ""]
        if r.get("failures"):
            out += ["**Failures**", code("\n".join(r["failures"]))]
        if r.get("stacks"):
            out += ["**Where it was when stopped** (stacks of the busiest processes)",
                    code(r["stacks"][:12000])]
        out += ["**Last lines**", code(r.get("tail", "")[-6000:]), "</details>"]
    out.append("")
    return out


def short(label, n=22):
    return label if len(label) <= n else label[: n - 1] + "…"


def bench_section(b):
    names = b["variants"]
    has = lambda n: n in names  # noqa: E731
    higher = b.get("higher_is_better", True)
    worse_word = "slower" if higher else "uses more"
    per = f", {b['seconds']} s each" if b.get("seconds") else ""
    out = [f"### {'Benchmarks' if higher else 'Resource use'}: {b['name']}", "",
           f"Median of {b['rounds']} interleaved rounds{per}, {b['unit']} "
           f"({'higher' if higher else 'lower'} is better). `default` = no lexcipher. "
           f"🐢 / 🚀: PR {worse_word} / {'faster' if higher else 'uses less'} than main by more than "
           f"{SLOWER:.0f} % and more than the spread between rounds"
           + (" (not judged with fewer than 3 rounds)" if b["rounds"] < 3 else "")
           + ("; key generation is never judged (its time is random)." if higher else "."), ""]
    head = "| | Operation | " + " | ".join(f"`{n}`" for n in names)
    sep = "|---|---|" + "---:|" * len(names)
    if has("main") and has("pr"):
        head += " | PR vs main"
        sep += "---:|"
    if has("default") and has("pr"):
        head += " | PR vs default"
        sep += "---:|"
    out += [head + " |", sep]
    slower, faster, chart_def, chart_main = [], [], [], []
    for row in b["rows"]:
        v = row["values"]
        spread = row.get("spread") or {}
        cells = [fmt_n(v.get(n)) for n in names]
        mark = ""
        extra = []
        if has("main") and has("pr"):
            if v.get("main") and v.get("pr"):
                d = (v["pr"] / v["main"] - 1) * 100
                noise = max(spread.get("main") or 0, spread.get("pr") or 0)
                judged = b["rounds"] >= 3 and "keygen" not in row["metric"]
                if not judged:
                    pass
                elif (d < -max(SLOWER, noise)) if higher else (d > max(SLOWER, noise)):
                    mark = "🐢"
                    slower.append((row["metric"], d))
                elif (d > max(SLOWER, noise)) if higher else (d < -max(SLOWER, noise)):
                    mark = "🚀"
                    faster.append((row["metric"], d))
                extra.append(f"{d:+.1f} %")
                chart_main.append((row["metric"], v["pr"] / v["main"] * 100))
            else:
                extra.append("—")
        if has("default") and has("pr"):
            if v.get("default") and v.get("pr"):
                d = (v["pr"] / v["default"] - 1) * 100
                extra.append(f"{d:+.1f} %")
                chart_def.append((row["metric"], v["pr"] / v["default"] * 100))
            else:
                extra.append("—")
        out.append(f"| {mark} | {row['metric']} | " + " | ".join(cells + extra) + " |")
    out.append("")
    what = "speed" if higher else "cost"
    for title, data in ((f"PR {what} as % of default (100 = same as no lexcipher)", chart_def),
                        (f"PR {what} as % of main (100 = unchanged)", chart_main)):
        if len(data) < 2:
            continue
        top = max(120, max(p for _, p in data) * 1.05)
        labels = ", ".join(f'"{short(m)}"' for m, _ in data)
        vals = ", ".join(f"{p:.1f}" for _, p in data)
        line = ", ".join("100" for _ in data)
        out += ["<details><summary>📊 " + title + "</summary>", "",
                "```mermaid", "xychart-beta horizontal", f'    title "{title}"',
                f"    x-axis [{labels}]", f'    y-axis "%" 0 --> {top:.0f}',
                f"    bar [{vals}]", f"    line [{line}]", "```", "", "</details>", ""]
    return out, slower, faster


def flame_section(fl):
    if not fl:
        return []
    pages = os.environ.get("BISBIS_PAGES", "").rstrip("/")
    out = ["### Flamegraphs", ""]
    for f in fl:
        out.append(f"**{f['name']}**: {f.get('lexcipher_pct', 0):.1f} % of CPU time is in stacks "
                   "that pass through lexcipher (its own code and what it calls)")
        if pages and f.get("png"):
            out += ["", f"[![{f['name']}]({pages}/{f['png']})]({pages}/{f['svg']})",
                    "", f"[Open the interactive graph]({pages}/{f['svg']})"]
        else:
            out.append(f"(graph in the run's `flame` artifact: `{f.get('svg', '')}`)")
        if f.get("top"):
            out += ["", "<details><summary>Hottest functions (self time)</summary>", "",
                    "| Function | Self % |", "|---|---:|"]
            out += [f"| `{fn[:90]}` | {pct:.1f} |" for fn, pct in f["top"][:15]]
            out += ["", "</details>"]
        out.append("")
    return out


def main():
    d = sys.argv[1] if len(sys.argv) > 1 else "results"
    res = load(d)
    groups = {}
    for r in res:
        groups.setdefault(r.get("kind") or r.get("suite", "tests"), []).append(r)
    cmd = os.environ.get("BISBIS_COMMAND", "")
    head = os.environ.get("BISBIS_HEAD", "")[:7]
    base = os.environ.get("BISBIS_BASE", "")[:7]
    run = os.environ.get("BISBIS_RUN_URL", "")

    summary, body = [], []
    titles = {"tests": "Tests", "cpu": "CPU: loops and hangs", "leaks": "Memory leaks"}
    for key in ("tests", "cpu", "leaks"):
        rows = groups.get(key, [])
        if not rows:
            continue
        bad = [r for r in rows if r["status"] != "pass"]
        passed = sum(r["passed"] for r in rows)
        failed = sum(r["failed"] for r in rows)
        loops = [r["name"] for r in rows if r["status"] in ("loop", "hang", "timeout")]
        txt = f"{passed} passed, {failed} failed in {len(rows)} scripts"
        if loops:
            txt += f"; stopped (loop / hang / timeout): {', '.join(loops)}"
        summary.append(f"| {'❌' if bad else '✅'} | {titles[key]} | {txt} |")
        body += watch_section(titles[key], rows)
    for b in groups.get("bench", []):
        part, slower, faster = bench_section(b)
        body += part
        hi = b.get("higher_is_better", True)
        if slower:
            txt = ("slower than main: " if hi else "uses more than main: ") + ", ".join(
                f"{m} ({d:+.0f} %)" for m, d in slower[:6])
        else:
            txt = (f"nothing {'slower' if hi else 'more costly'} than main by more than {SLOWER:.0f} %")
        if faster:
            txt += f"; faster: {len(faster)}"
        kind = "Benchmarks" if hi else "Resource use"
        summary.append(f"| {'🐢' if slower else '✅'} | {kind} ({b['name']}) | {txt} |")
    if groups.get("flame"):
        summary.append(f"| 🔥 | Flamegraphs | {len(groups['flame'])} graphs below |")
        body += flame_section(groups["flame"])
    asked = json.loads(os.environ.get("BISBIS_SUITES") or "[]")
    have = {r.get("suite") for r in res}
    for suite in asked:
        if suite not in have:
            summary.append(f"| ❔ | {suite} | no results: the job stopped before the suite wrote any "
                           "(build or setup failure); see the run log |")
    if not summary:
        summary.append("| ❔ | Nothing | no suite produced results; see the run log |")

    lines = [MARKER,
             f'<img src="{AVATAR}" width="56" align="left" alt="bisbis">',
             f"**bisbis** ran `{cmd or 'tests'}` on `{head}`" + (f" against main `{base}`" if base else "")
             + (f" · [run log]({run})" if run else ""), "<br clear=\"left\">", "",
             "| | Suite | Result |", "|---|---|---|", *summary, "", *body,
             "<sub>Mention <code>@bisbis help</code> for the commands.</sub>"]
    text = "\n".join(lines)
    if len(text) > 64000:                 # GitHub's comment limit is 65536 characters
        text = text[:63000] + "\n\n…(cut: the full report is in the run's artifacts)\n"
    print(text)


if __name__ == "__main__":
    main()
