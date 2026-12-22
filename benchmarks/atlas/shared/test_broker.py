"""Synthetic fixtures only. No model, network, or archived runtime required."""

import json
import tempfile
import unittest
from pathlib import Path

from broker import STANDARD, TARGETED, Broker, digest


def context(prompt):
    return json.loads(prompt.rsplit("\n", 1)[-1])


def persisted(obj):
    return json.loads(json.dumps(obj, sort_keys=True))


def finding(answer="supported", quotes=("apple",)):
    return json.dumps(
        dict(answer=answer, evidence=[dict(source=f"S{i}", quote=q) for i, q in enumerate(quotes, 1)])
    )


class TestBroker(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.layers = Path(tmp.name)
        self.setup_sources(["apple apple", "berry", "cherry"])

    def setup_sources(self, values):
        self.files = {}
        self.raw = values
        for i, value in enumerate(values):
            key = digest(value)
            self.files[f"src/f{i:02}.py"] = key
            dest = self.layers / key[:2] / key
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(value.encode())
        self.b = Broker("Where is apple defined?", self.files, self.layers)

    def select(self, ids, terms=("apple",)):
        self.calls = {}

        def ask(stage, prompt):
            self.calls[stage] = prompt
            return json.dumps(dict(terms=list(terms), verify=ids))

        result = self.b.select(ask)
        self.assertEqual(list(self.calls), ["search", "select"])
        self.assertEqual(result["prompt_sha256"], {s: digest(p) for s, p in self.calls.items()})
        return persisted(result)

    def run_branch(
        self,
        selection,
        findings=None,
        targeted=False,
        inspect='{"verify":[2]}',
        final="<<FINAL_ANSWER>>example<<FINAL_ANSWER>>",
    ):
        calls = {}

        def ask(stage, prompt):
            self.assertNotIn(stage, calls)
            calls[stage] = prompt
            return inspect if stage == "inspect" else final

        out, evidence = self.b.answer(selection, findings, targeted, ask)
        self.assertEqual(out, final)
        self.assertEqual(list(calls), ["inspect", "answer"])
        for stage, prompt in calls.items():
            self.assertEqual(evidence["prompt_sha256"][stage], digest(prompt))
        self.assertEqual(evidence, persisted(evidence))
        return calls, evidence

    def test_same_frozen_evidence_only_verification_changes(self):
        sel = self.select([0, 1, 1, "0", False, -1, 200])
        self.assertEqual(sel["groups"], [[0], [1]])
        jobs = self.b.jobs(sel)
        self.assertEqual([context(j)["sources"] for j in jobs], [{"S1": t} for t in self.raw[:2]])
        self.assertNotIn("berry", jobs[0])
        self.assertNotIn("apple apple", jobs[1])
        self.assertNotIn("src/f00.py", jobs[1])
        rows = [self.b.audit(sel, 0, finding()), self.b.audit(sel, 1, finding("DO_NOT_SHOW"))]
        self.assertFalse(rows[0]["references"][0]["unique"])
        self.assertIsNone(rows[1]["finding"])
        before = persisted([sel, rows])
        ad, ev1 = self.run_branch(sel, rows)
        at, ev2 = self.run_branch(persisted(sel), persisted(rows), True)
        solo, ev3 = self.run_branch(sel)
        self.assertEqual(before, [sel, rows])
        self.assertEqual(ad["inspect"].replace(STANDARD, TARGETED), at["inspect"])
        self.assertEqual(ad["answer"], at["answer"])
        self.assertEqual(ev1["evidence_sha256"], ev2["evidence_sha256"])
        self.assertEqual(ev1["inspect_evidence_sha256"], ev2["inspect_evidence_sha256"])
        self.assertEqual(ev3["verified"], ev2["verified"])
        self.assertTrue(ev1["readers"][0]["delivered"])
        for stage in ad:
            self.assertNotIn("DO_NOT_SHOW", ad[stage])
            self.assertIsNone(context(ad[stage])["readers"][1]["finding"])
            self.assertNotIn("readers", context(solo[stage]))
            self.assertEqual(context(solo[stage])["verified"], context(at[stage])["verified"])

    def test_audit_requires_each_assigned_source_verbatim(self):
        self.setup_sources(["apple", "berry", "cherry"])
        sel = self.select([0, 1, 2])
        self.assertEqual(sel["groups"], [[0, 2], [1]])
        valid = finding(quotes=["apple", "cherry"])
        for bad in [
            None,
            "",
            "[]",
            "oops",
            valid.replace("apple", "Apple"),
            valid.replace("S1", "S3"),
            valid.replace("cherry", "berry"),
            valid.replace("supported", ""),
            valid.replace("apple", " "),
            valid.replace('"answer":', '"answer":"duplicate","answer":'),
            valid.replace("supported", r"\ud800"),
            finding(),
        ]:
            with self.subTest(reply=bad):
                held = self.b.audit(sel, 0, bad)
                self.assertEqual(
                    held, dict(sources=["src/f00.py", "src/f02.py"], references=[], finding=None)
                )
        row = self.b.audit(sel, 0, valid)
        self.assertEqual(json.loads(valid), row["finding"])
        self.assertEqual([r["id"] for r in row["references"]], [0, 2])
        with self.assertRaises(ValueError):
            self.b.audit(sel, -1, valid)
        with self.assertRaises(ValueError):
            self.run_branch(sel, [row])
        row["finding"]["evidence"][0]["quote"] = "fabricated"
        with self.assertRaises(ValueError):
            self.run_branch(sel, [row, self.b.audit(sel, 1, None)])

    def test_reader_byte_and_count_limits(self):
        self.setup_sources(["é" * 64_000, "x" * 128_001, " ", "a" * 127_999, "b", "c"])
        sel = self.select(list(range(6)))
        self.assertEqual(sel["groups"], [[0], [3, 4]])
        for job in self.b.jobs(sel):
            self.assertEqual(sum(len(s.encode()) for s in context(job)["sources"].values()), 128_000)
        self.setup_sources([str(i).zfill(2) for i in range(20)])
        sel = self.select(list(range(20)))
        self.assertEqual(sel["groups"], [list(range(0, 16, 2)), list(range(1, 16, 2))])
        self.assertEqual(len(sel["initial"]), 14)

    def test_excerpts_offsets_and_no_supplement(self):
        self.setup_sources(["é" * 20000 + "apple" + "x" * 80000, "z" * 80000])
        sel = self.select(["src/f00.py"])
        calls, ev = self.run_branch(sel, inspect='{"verify":["1"]}')
        ctx = context(calls["answer"])
        self.assertEqual(set(ctx), {"verified", "additional"})
        for stage, start, size in [("verified", 9500, 42000), ("additional", 0, 46000)]:
            (ref,) = ev[stage]
            (text,) = ctx[stage].values()
            self.assertEqual(ref["start"], start)
            self.assertEqual(ref["end"], start + size)
            self.assertEqual(ref["sha256"], self.files[ref["path"]])
            self.assertEqual(text, self.raw[ref["id"]][start : start + size])
            self.assertEqual(digest(text), ref["excerpt_sha256"])

    def test_reader_prefix_and_missed_delegation(self):
        sel = self.select([0])
        row = self.b.audit(sel, 0, finding("a" * 6501))
        calls, ev = self.run_branch(sel, [row])
        self.assertFalse(ev["readers"][0]["delivered"])
        self.assertEqual(len(context(calls["answer"])["readers"][0]["finding"]), 6500)
        sel = self.select([])
        self.assertEqual(self.b.jobs(sel), [])
        calls, ev = self.run_branch(sel, [], True, inspect="invalid", final="")
        self.assertEqual(context(calls["answer"])["readers"], [])
        self.assertEqual(ev["files"], [0, 1, 2])
        self.assertIn("direct evidence", calls["inspect"])

    def test_different_requests_do_not_leak_across_branches(self):
        sel = self.select([0], terms=["term" + str(i) for i in range(20)])
        self.assertEqual(len(sel["terms"]), 12)
        rows = [self.b.audit(sel, 0, None)]
        first, _ = self.run_branch(sel, rows, True, '{"terms":["berry"]}', "first output")
        second, _ = self.run_branch(sel, rows)
        self.assertIn("berry", context(first["answer"])["additional"].values())
        self.assertNotIn("berry", context(second["answer"])["additional"].values())
        self.assertNotIn("first output", str(second))

    def test_pins_and_cap_fail_closed(self):
        sel = self.select([0])
        with self.assertRaises(ValueError):
            Broker("another question", self.files, self.layers).jobs(sel)
        with self.assertRaises(ValueError):
            self.b.jobs(dict(sel, groups=[[1]]))
        with self.assertRaises(ValueError):
            Broker("é" * 180_000, self.files, self.layers).select(self.fail)
        with self.assertRaises(ValueError):
            Broker("question", {"bad": "../invalid"}, self.layers)
        self.b.paths[0].write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            self.b.answer(sel, None, False, self.fail)
        with self.assertRaises(RuntimeError):
            self.b.jobs(sel)


if __name__ == "__main__":
    unittest.main()
