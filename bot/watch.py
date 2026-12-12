#!/usr/bin/env python3
"""Run one command under a watchdog and write what happened as JSON.

    watch.py --name NAME --out results/x.json [--timeout 900] [--idle 120] -- cmd args...

The command runs in its own process group. Every second the watchdog samples the CPU time
and resident memory of the whole group (from /proc) and notes when the command last wrote
output. It stops the command when:

- it runs past --timeout                                        -> "timeout"
- it prints nothing for --idle seconds while burning CPU (>= 80 % of one core)  -> "loop"
- it prints nothing for --idle seconds while idle                -> "hang"

Before killing, it saves the stacks of the busiest processes (eu-stack, else gdb), so the
report shows where the loop or the deadlock is. Lines starting with PASS / FAIL / SKIP (the
style of the lexcipher test scripts) and cargo's "test result:" lines are counted.
"""
import argparse
import collections
import json
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import threading
import time

TICK = os.sysconf("SC_CLK_TCK")
PAGE = os.sysconf("SC_PAGE_SIZE")


def group_pids(pgid):
    pids = []
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            if os.getpgid(int(d)) == pgid:
                pids.append(int(d))
        except OSError:
            pass
    return pids


def proc_sample(pid):
    """(cpu seconds, rss bytes, command) of one process, or None."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            st = f.read()
        fields = st[st.rindex(")") + 2:].split()
        cpu = (int(fields[11]) + int(fields[12])) / TICK
        rss = int(fields[21]) * PAGE
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            cmd = f.read().replace(b"\0", b" ").decode(errors="replace").strip()
        return cpu, rss, cmd
    except (OSError, ValueError, IndexError):
        return None


def stacks(pids, limit=3):
    """Stacks of the busiest processes, as text."""
    out = []
    tool = shutil.which("eu-stack")
    gdb = shutil.which("gdb")
    for pid, cpu, cmd in pids[:limit]:
        if tool:
            argv = [tool, "-p", str(pid)]
        elif gdb:
            argv = [gdb, "-batch", "-p", str(pid), "-ex", "thread apply all bt"]
        else:
            out.append(f"# pid {pid} ({cmd}): no eu-stack or gdb to read the stack")
            continue
        try:
            r = subprocess.run(argv, capture_output=True, text=True, timeout=30)
            text = r.stdout or r.stderr
        except subprocess.TimeoutExpired:
            text = "(stack dump timed out)"
        out.append(f"# pid {pid}, {cpu:.1f}s CPU: {cmd[:200]}\n{text.strip()[:6000]}")
    return "\n\n".join(out)


def count_line(ln, c, failures, max_failures=30):
    s = ln.strip()
    if s.startswith("PASS"):
        c["passed"] += 1
    elif s.startswith("FAIL"):
        c["failed"] += 1
        if len(failures) < max_failures:
            failures.append(s[:300])
    elif s.startswith("SKIP"):
        c["skipped"] += 1
    m = re.search(r"test result: \w+\. (\d+) passed; (\d+) failed; (\d+) ignored", s)
    if m:
        c["passed"] += int(m.group(1))
        c["failed"] += int(m.group(2))
        c["skipped"] += int(m.group(3))
    # lexcipher-java tests/java/run.sh: "RESULT: 412 cases as expected" / "RESULT: 3 of 412 unexpected"
    m = re.search(r"RESULT: (\d+) cases as expected", s)
    if m:
        c["passed"] += int(m.group(1))
    m = re.search(r"RESULT: (\d+) of (\d+) unexpected", s)
    if m:
        c["failed"] += int(m.group(1))
        c["passed"] += int(m.group(2)) - int(m.group(1))
        if len(failures) < max_failures:
            failures.append(s[:300])
    if re.match(r"^test .* \.\.\. FAILED$", s) and len(failures) < max_failures:
        failures.append(s[:300])


def count(lines):
    c = {"passed": 0, "failed": 0, "skipped": 0}
    failures = []
    for ln in lines:
        count_line(ln, c, failures)
    return c, failures


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--suite", default="tests")
    ap.add_argument("--timeout", type=float, default=900)
    ap.add_argument("--idle", type=float, default=120)
    ap.add_argument("--log", help="where to keep the full output (default: next to --out)")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        ap.error("no command")
    log_path = a.log or re.sub(r"\.json$", "", a.out) + ".log"
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)

    start = time.monotonic()
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         start_new_session=True)
    pgid = p.pid
    tail = collections.deque(maxlen=60)
    c = {"passed": 0, "failed": 0, "skipped": 0}
    failures = []
    out_lock = threading.Lock()
    last_out = [time.monotonic()]

    def reader():
        with open(log_path, "w") as log:
            for raw in iter(p.stdout.readline, b""):
                ln = raw.decode(errors="replace")
                log.write(ln)
                log.flush()
                sys.stdout.write(ln)
                sys.stdout.flush()
                line = ln.rstrip("\n")
                with out_lock:
                    tail.append(line)
                    count_line(line, c, failures)
                last_out[0] = time.monotonic()

    t = threading.Thread(target=reader, daemon=True)
    t.start()

    seen = {}            # pid -> (cpu, cmd): keeps CPU of children that already exited
    peak_rss = 0
    window = []          # (time, total cpu) for the last --idle seconds
    status, why, dump = None, "", ""
    while p.poll() is None:
        time.sleep(1)
        now = time.monotonic()
        rss = 0
        for pid in group_pids(pgid):
            s = proc_sample(pid)
            if s:
                seen[pid] = (s[0], s[2])
                rss += s[1]
        peak_rss = max(peak_rss, rss)
        total = sum(c for c, _ in seen.values())
        window.append((now, total))
        while window and window[0][0] < now - a.idle:
            window.pop(0)
        quiet = now - last_out[0]
        if now - start > a.timeout:
            status, why = "timeout", f"still running after {a.timeout:.0f}s"
        elif quiet > a.idle and len(window) > 1:
            busy = (window[-1][1] - window[0][1]) / max(window[-1][0] - window[0][0], 1)
            if busy >= 0.8:
                status = "loop"
                why = f"no output for {quiet:.0f}s while using {busy * 100:.0f}% CPU"
            else:
                status = "hang"
                why = f"no output for {quiet:.0f}s, {busy * 100:.0f}% CPU (waiting on something)"
        if status:
            live = []
            for pid in group_pids(pgid):
                s = proc_sample(pid)
                if s:
                    live.append((pid, s[0], s[2]))
            live.sort(key=lambda x: -x[1])
            dump = stacks(live)
            os.killpg(pgid, signal.SIGKILL)
            break
    rc = p.wait()
    t.join(timeout=5)
    wall = time.monotonic() - start
    ru = resource.getrusage(resource.RUSAGE_CHILDREN)   # every reaped descendant, exactly
    cpu = max(sum(c for c, _ in seen.values()), ru.ru_utime + ru.ru_stime)
    # Not ru_maxrss: Linux carries this Python's own peak into every child at fork/exec, so it
    # would never read below ~17 MB. The /proc samples above are the tree's real RSS.
    with out_lock:
        counts = dict(c)
        fails = list(failures)
        tail_text = "\n".join(tail)
    if not status:
        if rc != 0:
            status = "fail"
        elif counts["failed"] > 0:
            status = "fail"
            why = f"exited 0 with {counts['failed']} failed"
        else:
            status = "pass"
    res = {
        "suite": a.suite, "name": a.name, "status": status, "why": why, "rc": rc,
        "wall_s": round(wall, 2), "cpu_s": round(cpu, 2),
        "cpu_ratio": round(cpu / wall, 2) if wall > 0 else 0,
        "peak_rss_mb": round(peak_rss / 2**20, 1),
        **counts, "failures": fails, "stacks": dump,
        "tail": tail_text, "log": os.path.basename(log_path),
        "cmd": " ".join(cmd)[:300],
    }
    with open(a.out, "w") as f:
        json.dump(res, f, indent=1)
    print(f"[bisbis] {a.name}: {status} {why} ({wall:.0f}s wall, {cpu:.0f}s CPU)", file=sys.stderr)
    sys.exit(0 if status == "pass" else 1)


if __name__ == "__main__":
    main()
