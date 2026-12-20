import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tf_fanout import cli, jobs, proposal, sandbox


class DiffTests(unittest.TestCase):
    def test_diff_limit_counts_utf8_bytes(self):
        prefix = "--- S1\n+++ S1\n@@ -1 +1 @@\n-a\n+"
        line = "x" * (64_000 - len(prefix) - 1)
        result, _ = proposal.apply_diff("a\n", prefix + line + "\n", "S1")
        self.assertEqual(result, (line + "\n").encode())
        with self.assertRaises(ValueError):
            proposal.apply_diff("a\n", prefix + line[1:] + "é\n", "S1")

    def test_preserves_suffix(self):
        header = "--- S1\n+++ S1\n"
        text = "one\ntwo\nthree\n"
        for hunk, expected in (
            ("@@ -1 +1 @@\n-one\n+new\n", b"new\ntwo\nthree\n"),
            ("@@ -2 +2 @@\n-two\n+new\n", b"one\nnew\nthree\n"),
            ("@@ -1,0 +2 @@\n+new\n", b"one\nnew\ntwo\nthree\n"),
        ):
            self.assertEqual(proposal.apply_diff(text, header + hunk, "S1")[0], expected)
        with self.assertRaises(ValueError):
            proposal.apply_diff(text, header + "@@ -1 +1 @@\n-one\n+one\n", "S1")

    def test_ranges(self):
        header = "--- S1\n+++ S1\n"
        diff = header + "@@ -0,0 +1 @@\n+new\n@@ -2,2 +3 @@\n two\n-three\n"
        result, _ = proposal.apply_diff("one\ntwo\nthree\n", diff, "S1")
        self.assertEqual(result, b"new\none\ntwo\n")

    def test_malformed_or_unsafe(self):
        valid = "--- S1\n+++ S1\n@@ -1 +1 @@\n-a\n+b\n"
        for diff in (
            valid.replace("S1", "../outside"),
            valid.replace("S1", "S2"),
            valid.replace("+++ S1", "+++ S2"),
            valid.replace("-a", "-missing"),
            valid.replace("+1", "+2"),
            valid.replace("-1", "-1,2"),
            valid.replace("+b", "+a"),
            valid.replace("+b", "+\0"),
            valid + "@@ -1 +1 @@\n-a\n+c\n",
            valid + valid,
            valid + "new mode 100755\n",
            valid.rstrip(),
        ):
            with self.assertRaises(ValueError):
                proposal.apply_diff("a\n", diff, "S1")


class CheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        root = self.folder / "project"
        root.mkdir()
        self.enterContext(contextlib.chdir(root))
        Path("app.py").write_text("TIMEOUT = 10\n")
        self.manifest = self.folder / "checks.toml"
        self.manifest.write_text(
            f'[checks.timeout]\nscript="test.py"\npython="{Path(sys.executable).resolve()}"\ntimeout=5\n'
        )
        (self.folder / "test.py").write_text('assert open("app.py").read().strip() == "TIMEOUT = 20"')
        self.args = ["execute", "--manifest", str(self.manifest), "--check", "timeout", "app.py"]

    def test_patch_limit_only_in_proposal_prompt(self):
        (job,) = jobs.prepare(Path.cwd(), [["job", "app.py"]])
        (edit,) = proposal.assign(Path.cwd(), [job], ["app.py"])
        self.assertIn("64,000 UTF-8 bytes", edit.prompt("change", ""))
        self.assertNotIn("64,000", job.prompt("read", ""))

    def test_reject_links_and_read_schema_extensions(self):
        (job,) = jobs.prepare(Path.cwd(), [["job", "app.py"]])
        obj = dict(answer="ok", evidence=[dict(source="S1", quote="TIMEOUT")], patch="extra")
        self.assertFalse(job.validate(json.dumps(obj)))
        os.link("app.py", "second.py")
        with self.assertRaises(ValueError):
            proposal.assign(Path.cwd(), [job], ["app.py"])

    def test_no_dispatch_on_bad_manifest_or_stop(self):
        bad = Path("local.toml")
        bad.write_bytes(self.manifest.read_bytes())
        Path(".tf-fanout").mkdir()
        Path(".tf-fanout/STOP").touch()
        with (
            patch.object(sandbox, "interpreter", return_value=Path(sys.executable).resolve()),
            patch.object(sandbox, "run_check") as launch,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(cli.main(self.args), 2)
            Path(".tf-fanout/STOP").unlink()
            self.assertEqual(cli.main(["execute", "--manifest", str(bad), *self.args[3:]]), 2)
            for invalid in ('command="sh"', 'python="fake"', 'script="../app.py"', "timeout=121"):
                original = self.manifest.read_text()
                key = invalid.split("=")[0]
                lines = [line for line in original.splitlines() if not line.startswith(key)]
                self.manifest.write_text("\n".join(lines + [invalid]))
                self.assertEqual(cli.main(self.args), 2)
                self.manifest.write_text(original)
            launch.assert_not_called()

    @unittest.skipUnless(
        sys.platform == "darwin" and (Path(sys.base_prefix) / "Python").is_file(),
        "requires macOS framework CPython",
    )
    def test_clean_snapshot_exit_and_digest(self):
        results = []
        for expected in (1, 0):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(self.args), expected)
            results.append(json.loads(out.getvalue()))
            Path("app.py").write_text("TIMEOUT = 20\n")
        self.assertEqual([r["status"] for r in results], ["FAILED", "PASSED"])
        self.assertNotEqual(results[0]["tree_sha256"], results[1]["tree_sha256"])
