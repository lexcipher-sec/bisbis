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
        r = watch("sh", "-c", "echo PASS a; echo SKIP b; echo 'test result: ok. 5 passed; 1 failed; 2 ignored'")
        self.assertEqual((r["passed"], r["failed"], r["skipped"]), (6, 1, 3))
        self.assertEqual(r["status"], "pass")

    def test_java_suite_result_lines(self):
        r = watch("sh", "-c", "echo 'RESULT: 412 cases as expected'; echo 'RESULT: 3 of 50 unexpected'")
        self.assertEqual((r["passed"], r["failed"]), (459, 3))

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
