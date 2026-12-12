"""Unit tests for the bot scripts:  python3 -m unittest discover -s tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bot"))

import command  # noqa: E402
import speed  # noqa: E402


def watch(*cmd, idle=3, timeout=20):
    d = tempfile.mkdtemp()
    out = os.path.join(d, "r.json")
    subprocess.run([sys.executable, os.path.join(ROOT, "bot", "watch.py"), "--name", "t", "--out", out,
                    "--idle", str(idle), "--timeout", str(timeout), "--", *cmd],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(out) as f:
        return json.load(f)


class Command(unittest.TestCase):
    def test_suites_in_order_without_duplicates(self):
        c = command.parse("thanks!\n@bisbis bench tests bench rounds=5")
        self.assertEqual(c["suites"], ["tests", "bench"])
        self.assertEqual(c["rounds"], 5)
        self.assertFalse(c["help"])

    def test_all_aliases_and_bounds(self):
        self.assertEqual(command.parse("@BisBis all")["suites"], command.SUITES)
        self.assertEqual(command.parse("@bisbis leak, flamegraph")["suites"], ["leaks", "flame"])
        self.assertEqual(command.parse("@bisbis bench rounds=99")["rounds"], 9)

    def test_help_and_unknown(self):
        self.assertTrue(command.parse("@bisbis")["help"])
        self.assertTrue(command.parse("@bisbis help")["help"])
        self.assertEqual(command.parse("@bisbis dance")["unknown"], ["dance"])

    def test_not_addressed(self):
        self.assertFalse(command.parse("cc @bisbisx tests")["addressed"])
        self.assertFalse(command.parse("ask bisbis later")["addressed"])


class Speed(unittest.TestCase):
    def test_parse_symmetric_and_public_key(self):
        out = "\n".join([
            "+DT:sha256:1:1024", "+R:332337:sha256:0.990000",
            "+DTP:384:sign:ecdsa:1", "+R7:3456:384:0.99",
            "+DTP:384:verify:ecdsa:1", "+R8:1524:384:1.00",
            "+DTP:3072:private:rsa sign:1", "+R1:498:3072:1.00",
            "+DTP:ML-KEM-768:encaps:1", "+R16:23947:ML-KEM-768:0.99",
        ])
        r = speed.parse(out, "X")
        self.assertAlmostEqual(r["X"], 332337 / 0.99)
        self.assertAlmostEqual(r["X sign"], 3456 / 0.99)
        self.assertAlmostEqual(r["X verify"], 1524.0)
        self.assertAlmostEqual(r["X rsa sign"], 498.0)
        self.assertAlmostEqual(r["X encaps"], 23947 / 0.99)


class Watch(unittest.TestCase):
    def test_pass_counts(self):
        r = watch("sh", "-c", "echo PASS a; echo SKIP b; echo 'test result: ok. 5 passed; 0 failed; 2 ignored'")
        self.assertEqual((r["passed"], r["failed"], r["skipped"]), (6, 0, 3))
        self.assertEqual(r["status"], "pass")

    def test_fail_line_with_zero_exit(self):
        r = watch("sh", "-c", "echo PASS ok; echo FAIL boom; exit 0")
        self.assertEqual((r["status"], r["rc"], r["failed"]), ("fail", 0, 1))
        self.assertEqual(r["failures"], ["FAIL boom"])
        self.assertIn("exited 0", r["why"])

    def test_failed_summary_with_zero_exit(self):
        r = watch("sh", "-c", "echo 'test result: ok. 5 passed; 1 failed; 2 ignored'; exit 0")
        self.assertEqual((r["status"], r["rc"], r["passed"], r["failed"]), ("fail", 0, 5, 1))

    def test_tail_bounded_at_60_lines(self):
        r = watch(sys.executable, "-c", "for i in range(1, 10001): print(f'line {i}')")
        self.assertEqual(r["status"], "pass")
        tail = r["tail"].splitlines()
        self.assertEqual(len(tail), 60)
        self.assertEqual(tail[0], "line 9941")
        self.assertEqual(tail[-1], "line 10000")

    def test_java_suite_result_lines(self):
        r = watch("sh", "-c", "echo 'RESULT: 412 cases as expected'; echo 'RESULT: 3 of 50 unexpected'")
        self.assertEqual((r["passed"], r["failed"], r["status"]), (459, 3, "fail"))

    def test_fail_exit(self):
        r = watch("sh", "-c", "echo FAIL x; exit 3")
        self.assertEqual((r["status"], r["rc"]), ("fail", 3))
        self.assertEqual(r["failures"], ["FAIL x"])

    def test_loop_is_stopped_with_a_stack(self):
        r = watch(sys.executable, "-c", "while True: pass")
        self.assertEqual(r["status"], "loop")
        self.assertIn("pid", r["stacks"])

    def test_hang_is_stopped(self):
        r = watch("sleep", "60")
        self.assertEqual(r["status"], "hang")

    def test_timeout(self):
        r = watch("sh", "-c", "while true; do echo tick; sleep 1; done", idle=30, timeout=3)
        self.assertEqual(r["status"], "timeout")


class JvmStart(unittest.TestCase):
    """bot/jvmstart.py against a fake `java`: more classes and JIT lines with an agent."""

    def test_counts_and_install_time(self):
        d = tempfile.mkdtemp()
        java = os.path.join(d, "java")
        with open(java, "w") as f:
            f.write("""#!/bin/sh
n=10; jit=4; for a in "$@"; do case $a in -javaagent:*) n=30; jit=9;; esac; done
for a in "$@"; do case $a in
  -Xlog:class+load*) i=0; while [ $i -lt $n ]; do echo "[0.01s][info][class,load] C$i source: jrt:/java.base"; i=$((i+1)); done;;
  -XX:+PrintCompilation) i=0; while [ $i -lt $jit ]; do echo "     4$i   $i       3       a.B::c (5 bytes)"; i=$((i+1)); done;;
  -Dlexcipher.log=true) echo "[lexcipher] agent installed in 123 ms" >&2;;
esac; done
echo "loaded 6000"
""")
        os.chmod(java, 0o755)
        plain, agent = os.path.join(d, "d.json"), os.path.join(d, "a.json")
        with open(plain, "w") as f:
            json.dump({"java_opts": [], "env": {}}, f)
        with open(agent, "w") as f:
            json.dump({"java_opts": ["-javaagent:x.jar"], "env": {}}, f)
        out = os.path.join(d, "r.json")
        subprocess.run([sys.executable, os.path.join(ROOT, "bot", "jvmstart.py"),
                        "--variant", f"default={plain}", "--variant", f"pr={agent}",
                        "--case", "start={java} Main", "--runs", "2", "--out", out],
                       env=dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"]),
                       check=True, stderr=subprocess.DEVNULL)
        with open(out) as f:
            r = json.load(f)
        self.assertFalse(r["higher_is_better"])
        rows = {x["metric"]: x["values"] for x in r["rows"]}
        self.assertEqual(rows["start: classes loaded"], {"default": 10, "pr": 30})
        self.assertEqual(rows["start: JIT compilations"], {"default": 4, "pr": 9})
        self.assertEqual(rows["start: agent install ms"], {"default": None, "pr": 123})


class JavaVersions(unittest.TestCase):
    """{java@N}: Java N from $JAVA_HOME_N_X64; Java 8 counted with -verbose:class; missing N left out."""

    def test_java8_and_missing_version(self):
        d = tempfile.mkdtemp()
        home8 = os.path.join(d, "jdk8")
        os.makedirs(os.path.join(home8, "bin"))
        java = os.path.join(home8, "bin", "java")
        with open(java, "w") as f:
            f.write("""#!/bin/sh
for a in "$@"; do case $a in
  -Xlog:*) echo "Unrecognized option: $a" >&2; exit 1;;
  -verbose:class) echo "[Opened /jdk8/rt.jar]"; i=0; while [ $i -lt 7 ]; do echo "[Loaded C$i from /jdk8/rt.jar]"; i=$((i+1)); done;;
  -XX:+PrintCompilation) echo "     12    1       3       a.B::c (5 bytes)";;
esac; done
""")
        os.chmod(java, 0o755)
        v = os.path.join(d, "v.json")
        with open(v, "w") as f:
            json.dump({"java_opts": [], "env": {}}, f)
        out = os.path.join(d, "r.json")
        env = dict(os.environ, JAVA_HOME_8_X64=home8)
        env.pop("JAVA_HOME_99_X64", None)
        subprocess.run([sys.executable, os.path.join(ROOT, "bot", "jvmstart.py"), "--variant", f"default={v}",
                        "--case", "Java 8: start={java@8} Main", "--case", "Java 99: start={java@99} Main",
                        "--runs", "1", "--out", out], env=env, check=True, stderr=subprocess.DEVNULL)
        with open(out) as f:
            rows = {x["metric"]: x["values"] for x in json.load(f)["rows"]}
        self.assertEqual(rows["Java 8: start: classes loaded"], {"default": 7})
        self.assertEqual(rows["Java 8: start: JIT compilations"], {"default": 1})
        self.assertFalse(any(k.startswith("Java 99") for k in rows))


class Report(unittest.TestCase):
    def render(self, files, **env):
        d = tempfile.mkdtemp()
        for name, data in files.items():
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            with open(os.path.join(d, name), "w") as f:
                json.dump(data, f)
        e = dict(os.environ, **env)
        return subprocess.run([sys.executable, os.path.join(ROOT, "bot", "report.py"), d],
                              capture_output=True, text=True, env=e, check=True).stdout

    def bench(self, main, pr, rounds=3, spread=1.0):
        return {"kind": "bench", "suite": "bench", "name": "b", "unit": "ops/s", "rounds": rounds,
                "variants": ["default", "main", "pr"],
                "rows": [{"metric": "SHA-256", "values": {"default": 100.0, "main": main, "pr": pr},
                          "spread": {"default": spread, "main": spread, "pr": spread}},
                         {"metric": "AES", "values": {"default": 50.0, "main": 50.0, "pr": 50.0},
                          "spread": {"default": 1.0, "main": 1.0, "pr": 1.0}}]}

    def test_regression_flagged(self):
        md = self.render({"bench/b.json": self.bench(100.0, 70.0)})
        self.assertIn("🐢", md)
        self.assertIn("-30.0 %", md)
        self.assertIn("xychart-beta", md)

    def test_noise_and_single_round_not_flagged(self):
        self.assertNotIn("| 🐢 |", self.render({"bench/b.json": self.bench(100.0, 80.0, spread=40.0)}))
        self.assertNotIn("| 🐢 |", self.render({"bench/b.json": self.bench(100.0, 70.0, rounds=1)}))

    def test_failure_details_and_missing_suite(self):
        md = self.render({"tests/a.json": {
            "suite": "tests", "name": "core.sh", "status": "loop", "why": "no output for 120s",
            "rc": -9, "wall_s": 130, "cpu_s": 128, "cpu_ratio": 0.98, "peak_rss_mb": 12,
            "passed": 3, "failed": 0, "skipped": 0, "failures": [], "stacks": "#0 spin()",
            "tail": "PASS x"}}, BISBIS_SUITES='["tests", "leaks"]')
        self.assertIn("🔁", md)
        self.assertIn("#0 spin()", md)
        self.assertIn("| ❔ | leaks |", md)


if __name__ == "__main__":
    unittest.main()
