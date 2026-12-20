"""Offline coverage of the matched runner and its cost report."""

import csv
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from benchmarks import matched, summarize


class MatchedTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.enterContext(
            patch.dict(
                os.environ,
                NEBIUS_API_KEY="fixture",
                TF_CHAT_URL="https://api.tokenfactory.nebius.com/v1/chat/completions",
            )
        )
        self.enterContext(patch("shutil.which", return_value="fixture"))
        self.enterContext(patch("builtins.print"))

    def test_high_matrix_and_medium_default(self):
        self.enterContext(patch("benchmarks.matched.time.monotonic", side_effect=range(156)))

        def coordinator(folder, data, model, effort, root):
            self.assertEqual(effort, "high" if root.name == "high" else "medium")
            self.assertEqual(len(data), 6)
            return {}, 100, 12, 20, 0, 0.001 if model == "fable" else None

        with (
            patch.object(matched, "coordinator", coordinator),
            patch.object(
                matched, "workers", side_effect=lambda _, inputs, root: (inputs, [60, 20], 10, 0)
            ) as workers,
        ):
            matched.main(self.root / "high", high="all")
            self.assertEqual(workers.call_count, 36)
            matched.main(self.root / "medium")
        with (self.root / "high/pairs.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 72)
        self.assertEqual(len(list(summarize.summarize(rows))), 12)
        self.assertEqual([r["arm"] for r in rows[:6]], ["solo", "fanout", "fanout", "solo", "solo", "fanout"])
        self.assertEqual(len(list(matched.schedule("astra", "sol", False))), 4)
        with (self.root / "medium/pairs.csv").open() as f:
            reader = csv.DictReader(f)
            self.assertEqual(reader.fieldnames, matched.FIELDS)
            self.assertEqual(len(list(reader)), 6)
        for bad in (
            rows[:-1],
            rows + [rows[0]],
            rows[6:36] + rows[36:-6],
            [r for r in rows if r["size"] == "short"],
            [dict(rows[0], claude_usd=""), *rows[1:]],
        ):
            with self.assertRaises(ValueError):
                list(summarize.summarize(bad))

    def test_missing_high_usage_stops_before_next_paid_step(self):
        with patch.object(matched, "workers") as workers, patch.object(matched, "coordinator") as call:
            call.return_value = ({}, 100, 12, 20, None, None)
            with self.assertRaisesRegex(ValueError, "Missing coordinator usage"):
                matched.main(self.root / "missing-write", high="sol")
            call.assert_called_once()
            workers.assert_not_called()

            call.reset_mock()
            call.return_value = ({}, 100, 12, 20, 0, None)
            workers.return_value = ({}, [60, 20], None, 0)
            with self.assertRaisesRegex(ValueError, "Missing worker cache"):
                matched.main(self.root / "missing-hit", high="sol")
            workers.assert_called_once()
            call.assert_called_once()

    def test_fable_usage_and_strict_json(self):
        result = dict(
            is_error=False,
            subtype="success",
            num_turns=1,
            modelUsage={"claude-fable-5-2": {}},
            usage=dict(
                input_tokens=5, cache_creation_input_tokens=20, cache_read_input_tokens=10, output_tokens=3
            ),
            total_cost_usd=0.000482,
            result='```json\n{"r1":null}\n```',
        )

        def run(cmd, **kw):
            self.assertEqual(cmd[cmd.index("--effort") + 1], "high")
            self.assertEqual(cmd[cmd.index("--tools") + 1], "")
            self.assertNotIn("NEBIUS_API_KEY", kw["env"])
            self.assertNotIn("TF_CHAT_URL", kw["env"])
            kw["stdout"].write(json.dumps(result).encode())

        with patch("subprocess.run", run):
            reply = matched.coordinator(self.root, {}, "fable", "high")
            self.assertEqual(reply, ({}, 35, 3, 10, 20, 0.000482))
            folder = self.root / "second"
            folder.mkdir()
            result["modelUsage"] = {"other": {}}
            with self.assertRaisesRegex(ValueError, "turn or model"):
                matched.coordinator(folder, {}, "fable", "high")

    def test_nested_stop_blocks_next_call(self):
        folder = self.root / "initial-long-sol/1-solo"
        folder.mkdir(parents=True)
        (self.root / "STOP").touch()
        with patch("subprocess.run") as launch:
            for call in (matched.coordinator, matched.workers):
                with self.assertRaisesRegex(RuntimeError, "Benchmark stopped"):
                    call(folder, {}, root=self.root)
            launch.assert_not_called()

    def test_cost_counts_cache_and_probe_once(self):
        row = dict(
            model=summarize.FABLE,
            arm="fanout",
            frontier_in=35,
            frontier_cached=10,
            frontier_write=20,
            frontier_out=3,
            claude_usd="0.000482",
            worker_in=100,
            worker_cached=50,
            worker_out=5,
        )
        self.assertAlmostEqual(summarize.cost(row), 0.0005033)
        self.assertAlmostEqual(summarize.cost(row, uncached=True), 0.000436)
        row.update(model="gpt-6.2-sol", frontier_write=0, claude_usd="")
        self.assertAlmostEqual(summarize.cost(row), 0.0001023)
        row["worker_cached"] = ""
        with self.assertRaises(ValueError):
            summarize.cost(row)
