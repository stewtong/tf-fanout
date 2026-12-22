"""Synthetic tests for incomplete, tied and split outcomes."""

import itertools
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from paired import estimate, matrix, strict


class TestComparisons(unittest.TestCase):
    def test_published_confirmation(self):
        root = Path(__file__).resolve().parents[1]
        data = json.loads((root / "results.json").read_text())
        result = estimate(data["comparisons"]["confirmation"]["counts"])
        self.assertEqual(result["pairs"], 55)
        self.assertEqual((result["comparator_passes"], result["candidate_passes"]), (9, 7))
        self.assertEqual((result["wins"], result["losses"], result["ties"]), (0, 2, 53))
        self.assertEqual(round(result["delta_pp"], 2), -3.64)
        self.assertEqual([round(x, 2) for x in result["full_range_pp"]], [-8.47, 3.39])

    def test_all_ties_in_cli(self):
        root = Path(__file__).resolve().parents[1]
        data = json.loads((root / "results.json").read_text())
        data["comparisons"]["confirmation"]["counts"] = [[48, 0, 1], [0, 7, 0], [0, 0, 3]]
        data["studies"]["confirmation"]["astra"].update(passes=7, failed=49)
        with TemporaryDirectory() as folder:
            dest = Path(folder)
            (dest / "shared").mkdir()
            for path in ("analyze.py", "shared/paired.py"):
                shutil.copyfile(root / path, dest / path)
            (dest / "results.json").write_text(json.dumps(data))
            output = subprocess.check_output([sys.executable, "-B", "-S", "analyze.py"], cwd=dest, text=True)
        self.assertIn("no discordant pairs", output)

    def test_ties(self):
        d = estimate(matrix([(0, 0), (1, 1)]))
        self.assertIsNone(d["p_one_sided"])
        self.assertEqual(d["ci95_pp"], [0, 0])

    def test_direction(self):
        d = estimate(matrix([(0, 1)] * 3 + [(1, 0)] + [(0, 0)]))
        self.assertEqual((d["wins"], d["losses"], d["delta_pp"]), (3, 1, 40))
        self.assertEqual(d["p_one_sided"], 5 / 16)

    def test_unknown_is_not_zero(self):
        pairs = [(1, 1), (0, None), (None, 1), (None, None)]
        d = estimate(matrix(pairs))
        self.assertEqual((d["pairs"], d["missing_pairs"], d["missing_scores"]), (1, 3, 4))
        possibilities = []
        for bits in itertools.product([0, 1], repeat=4):
            it = iter(bits)
            filled = [[next(it) if v is None else v for v in pair] for pair in pairs]
            possibilities.append(estimate(matrix(filled))["delta_pp"])
        self.assertEqual(d["full_range_pp"], [min(possibilities), max(possibilities)])

    def test_malformed(self):
        for bad in [True, 0.0, -1, "1", 2]:
            with self.assertRaises(ValueError):
                matrix([(bad, 1)])
        with self.assertRaises(ValueError):
            estimate(matrix([(None, 1)]))

    def test_strict(self):
        self.assertEqual(strict([True, True]), 1)
        self.assertEqual(strict([True, False]), 0)
        self.assertIsNone(strict([True, None]))
