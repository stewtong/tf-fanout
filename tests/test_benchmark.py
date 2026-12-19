"""Exercise the benchmark and real CLI with an offline worker."""

import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from benchmarks.run import correct, ledgers

ROOT = Path(__file__).resolve().parents[1]


class BenchmarkTests(unittest.TestCase):
    def test_workload_and_scoring(self):
        cases = list(ledgers())
        self.assertEqual(len(cases), 24)
        for column in (0, 1, 2):
            self.assertEqual(len({row[column] for row in cases}), 24)
        for _, text, total, posted in cases:
            rows = [line for line in text.splitlines() if " POSTED " in line]
            self.assertEqual(sum(int(line.split()[-1]) for line in rows), int(total))
            evidence = [{"source": "S1", "quote": row} for row in reversed(rows)]

            def score(answer, quotes):
                return correct(json.dumps({"answer": answer, "evidence": quotes}), total, posted)

            self.assertTrue(score(total, evidence))
            self.assertTrue(score(total, list(reversed(evidence))))
            self.assertFalse(correct("{", total, posted))
            self.assertFalse(score(int(total), evidence))
            self.assertFalse(score("0", evidence))
            self.assertFalse(score(total, evidence[:1]))
            self.assertFalse(score(total, [evidence[0]] * 2))
            self.assertFalse(score(total, [{"source": "S1", "quote": text}]))

    def invoke(self, scenario, expected, *widths):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        fake = base / "codex"
        shutil.copy(ROOT / "tests/fake_codex.py", fake)
        fake.chmod(0o700)
        env = {
            "HOME": str(base),
            "CODEX_HOME": str(base / "history"),
            "SCENARIO": scenario,
            "PATH": os.pathsep.join([str(base), str(Path(sys.executable).parent), os.defpath]),
        }
        output = base / "results"
        command = [
            sys.executable,
            "-B",
            str(ROOT / "benchmarks/run.py"),
            "--config",
            str(ROOT / "examples/five-routes.toml"),
            "--route",
            "primary",
            "--output",
            str(output),
            "--rounds",
            "2",
            "--widths",
            *widths,
        ]
        result = subprocess.run(command, cwd=base, env=env, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, expected, result.stdout)

        def read(name):
            with (output / name).open(newline="") as file:
                return list(csv.DictReader(file))

        return read("jobs.csv"), read("batches.csv")

    def test_successful_batches(self):
        jobs, batches = self.invoke("success", 0, "4")
        self.assertEqual([(r["status"], r["correct"]) for r in batches], [("COMPLETE", "24")] * 2)
        self.assertEqual([(r["status"], r["correct"]) for r in jobs], [("REVIEW", "1")] * 48)

    def test_rotation_and_incorrect_answers(self):
        jobs, batches = self.invoke("", 1, "4", "8")
        self.assertEqual(
            [(b["round"], b["width"]) for b in batches], [("1", "4"), ("1", "8"), ("2", "8"), ("2", "4")]
        )
        self.assertEqual(len(jobs), 96)
        self.assertTrue(all(j["status"] == "INVALID" and j["correct"] == "0" for j in jobs))
        for i, batch in enumerate(batches):
            self.assertEqual(batch["status"], "COMPLETE")
            for row in jobs[i * 24 : (i + 1) * 24]:
                self.assertGreater(float(row["start_offset_s"]), 0)
                self.assertGreater(float(row["seconds"]), 0)
                self.assertLess(
                    float(row["start_offset_s"]) + float(row["seconds"]), float(batch["wall_seconds"]) + 0.01
                )

    def test_failed_probe_stops_all_rounds(self):
        jobs, batches = self.invoke("badprobe", 2, "4", "8")
        self.assertEqual([b["status"] for b in batches], ["READINESS_FAILED"])
        self.assertEqual([j["status"] for j in jobs], ["UNSENT"] * 24)

    def test_emergency_stops_all_rounds(self):
        jobs, batches = self.invoke("stop", 2, "1", "4")
        self.assertEqual([b["status"] for b in batches], ["EMERGENCY_STOP"])
        self.assertEqual([j["status"] for j in jobs], ["INVALID"] + ["UNSENT"] * 23)

    def test_worker_failures_stay_on_hold(self):
        jobs, batches = self.invoke("fail", 1, "4")
        self.assertEqual([b["status"] for b in batches], ["COMPLETE"] * 2)
        self.assertEqual([j["status"] for j in jobs], ["HOLD"] * 48)
