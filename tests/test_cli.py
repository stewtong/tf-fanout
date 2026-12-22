"""Exercise the actual CLI and child process boundary without credentials or network."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cwd = Path(folder.name)
        for name in "abc":
            (self.cwd / f"{name}.txt").write_text(f"source {name}")
        shutil.copy(ROOT / "examples/five-routes.toml", self.cwd / "tf-fanout.toml")
        fake = self.cwd / "codex"
        shutil.copy(ROOT / "tests/fake_codex.py", fake)
        fake.chmod(0o700)
        (self.cwd / "empty").mkdir()

    def invoke(self, *flags, scenario="", expected=0, path=None, env=None, args=None):
        environment = {
            "PATH": path
            if path is not None
            else os.pathsep.join([str(self.cwd), str(Path(sys.executable).parent), os.defpath]),
            "CODEX_HOME": str(self.cwd / "history"),
            "PYTHONPATH": str(ROOT),
            "HOME": str(self.cwd),
            "SCENARIO": scenario,
        }
        environment.update(env or {})
        cmd = [
            sys.executable,
            "-B",
            "-m",
            "tf_fanout",
        ]
        cmd += args or [
            "--goal",
            "read",
            "--job",
            "a",
            "a.txt",
            "--job",
            "b",
            "b.txt",
            "--job",
            "c",
            "c.txt",
            *flags,
        ]
        result = subprocess.run(
            cmd,
            env=environment,
            cwd=self.cwd,
            text=True,
            timeout=20,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        self.assertEqual(result.returncode, expected, result.stdout)
        return result.stdout

    def test_propose(self):
        target = self.cwd / "timeout.py"
        target.write_text("TIMEOUT = 10\nRETRIES = 3\n")
        args = [
            "propose",
            "--goal",
            "double timeout",
            "--job",
            "fix",
            "a.txt",
            "timeout.py",
            "--edit",
            "timeout.py",
        ]
        self.invoke(args=args + ["--edit", "a.txt"], expected=2)
        self.invoke(args=args + ["--job", "again", "timeout.py"], expected=2)
        self.assertFalse((self.cwd / "trace").exists())
        for scenario in ("escape", "invent", "tool", "missing"):
            self.assertIn("HOLD", self.invoke(args=args, scenario=scenario, expected=1))
        self.assertFalse(list(self.cwd.glob(".tf-fanout/run-*/*.patch")))
        self.assertIn("REVIEW", self.invoke(args=args))
        (patch,) = self.cwd.glob(".tf-fanout/run-*/fix.patch")
        self.assertTrue(patch.read_text().startswith("--- a/timeout.py\n+++ b/timeout.py\n"))
        self.assertEqual(target.read_text(), "TIMEOUT = 10\nRETRIES = 3\n")
        receipt = patch.with_suffix(".checks.json")
        from tf_fanout import checks, jobs

        root = self.cwd.resolve()
        (job,) = jobs.prepare(root, [["fix", "a.txt", "timeout.py"]])
        self.assertEqual(checks.rebuild(root, job, receipt.resolve())[1], b"TIMEOUT = 20\nRETRIES = 3\n")
        if sys.platform == "darwin" and (Path(sys.base_prefix) / "Python").is_file():
            with tempfile.TemporaryDirectory() as tmp:
                manifest = Path(tmp).resolve() / "checks.toml"
                manifest.write_text(
                    f'[checks.fix]\npython="{Path(sys.executable).resolve()}"\nscript="verify.py"\ntimeout=5\n'
                )
                manifest.with_name("verify.py").write_text(
                    r'assert open("timeout.py").read() == "TIMEOUT = 20\nRETRIES = 3\n"'
                )
                result = self.invoke(
                    args=[
                        "execute",
                        "--manifest",
                        str(manifest),
                        "--check",
                        "fix",
                        "--proposal",
                        str(receipt.resolve()),
                        "a.txt",
                        "timeout.py",
                    ]
                )
                self.assertEqual(json.loads(result)["changed"], ["timeout.py"])
                self.assertEqual(target.read_text(), "TIMEOUT = 10\nRETRIES = 3\n")
        for file in (target, patch, patch.with_suffix(".answer.txt"), receipt):
            data = file.read_bytes()
            file.write_bytes(data + b"x")
            (changed,) = jobs.prepare(root, [["fix", "a.txt", "timeout.py"]])
            with self.assertRaises(ValueError):
                checks.rebuild(root, changed, receipt.resolve())
            file.write_bytes(data)

    def trace(self):
        return (self.cwd / "trace").read_text().splitlines()

    def runfile(self, name):
        (path,) = (self.cwd / ".tf-fanout").glob("run-*/" + name)
        return json.loads(path.read_text())

    def exported(self):
        (path,) = (self.cwd / ".tf-fanout").glob("run-*/usage.jsonl")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        text = path.read_text()
        for private in ("source a", ".txt", "private", "session", "sha256", "prompt", str(self.cwd)):
            self.assertNotIn(private, text)
        return [json.loads(line) for line in text.splitlines()]

    def test_export_opt_in(self):
        self.invoke("--dry-run", "--export-usage")
        self.assertFalse((self.cwd / ".tf-fanout").exists())
        self.invoke()
        self.assertFalse(list((self.cwd / ".tf-fanout").glob("run-*/usage.jsonl")))

    def test_usage_includes_failed_probes_and_preserves_job_order(self):
        self.invoke("--export-usage", "-j", "2", scenario="outage")
        header, *rows = self.exported()
        self.assertEqual(
            (header["version"], header["jobs"], header["parallelism"], header["attempts"]), (1, 3, 2, 8)
        )
        self.assertTrue(header["complete"])
        self.assertEqual([r["status"] for r in rows], ["FAILED"] * 4 + ["READY"] + ["REVIEW"] * 3)
        self.assertEqual([r["attempt"] for r in rows], list(range(1, 9)))
        self.assertEqual([r["job"] for r in rows], [None] * 5 + [1, 2, 3])
        self.assertIsNone(rows[0]["input"])
        self.assertEqual(rows[0]["reason"], "http_503")
        for r in rows[4:]:
            self.assertEqual((r["input"], r["cached"], r["output"]), (10, 4, 7))
            self.assertLessEqual(r["elapsed_ms"], header["wall_ms"])

    def test_held_answers_still_cost_tokens(self):
        self.invoke("--export-usage", scenario="invent", expected=1)
        _, _, *workers = self.exported()
        self.assertEqual([(r["status"], r["input"]) for r in workers], [("HOLD", 10)] * 3)

    def test_failed_audit_has_no_trusted_usage(self):
        self.invoke("--export-usage", scenario="tool", expected=1)
        _, _, *workers = self.exported()
        self.assertEqual([(r["reason"], r["input"]) for r in workers], [("audit_failed", None)] * 3)

    def test_no_route_exports_incomplete_batch(self):
        self.invoke("--export-usage", scenario="auth", expected=2)
        header, probe = self.exported()
        self.assertFalse(header["complete"])
        self.assertEqual(probe["status"], "FAILED")
        self.assertIsNone(probe["input"])

    def test_wrapper_uses_evidence_only_mode(self):
        (self.cwd / "codex").rename(self.cwd / "codex-tf")
        cfg = self.cwd / "tf-fanout.toml"
        cfg.write_text(cfg.read_text().replace('backend = "codex"', 'backend = "codex-tf"'))
        target = json.loads(self.invoke("--dry-run"))["targets"]["primary"]
        self.assertEqual(target["tool_policy"], "codex_restrictions_and_audit")
        self.invoke("--route", "primary")
        self.assertEqual(self.runfile("a.checks.json")["status"], "REVIEW")

    def test_codex_controls_cover_probe_and_worker(self):
        home = self.cwd / "history"
        home.mkdir()
        (self.cwd / ".codex").mkdir()
        for path, name in (
            (home / "config.toml", "user"),
            (home / "reader.config.toml", "profile"),
            (self.cwd / ".codex/config.toml", "project"),
        ):
            path.write_text(f'[mcp_servers.{name}]\ncommand="never-start"\n')
        cfg = self.cwd / "tf-fanout.toml"
        cfg.write_text(cfg.read_text().replace("[routes.primary]", '[routes.primary]\nprofile="reader"'))
        plan = json.loads(self.invoke("--dry-run"))
        self.assertTrue(
            all(t["tool_policy"] == "codex_restrictions_and_audit" for t in plan["targets"].values())
        )
        self.assert_clean()
        self.invoke("--route", "primary", scenario="servers")

    def test_bad_codex_config_stops_before_probe(self):
        home = self.cwd / "history"
        home.mkdir()
        (home / "config.toml").write_text("[mcp_servers.unclosed")
        result = self.invoke(expected=2)
        self.assertIn("cannot determine Codex worker MCP settings", result)
        self.assertNotIn("unclosed", result)
        self.assertFalse((self.cwd / "trace").exists())

    def test_missing_evidence_stays_on_hold(self):
        self.invoke(scenario="missing", expected=1)
        receipt = self.runfile("a.checks.json")
        self.assertEqual((receipt["status"], receipt["reason"]), ("HOLD", "insufficient_evidence"))

    def test_evidenced_negative_can_be_reviewed(self):
        self.invoke(scenario="negative")
        self.assertEqual(self.runfile("a.checks.json")["status"], "REVIEW")

    def test_checkout_default_without_a_launcher(self):
        shutil.copy(ROOT / "tf-fanout.toml", self.cwd)
        plan = json.loads(self.invoke("--dry-run", path=str(self.cwd / "empty")))
        self.assertEqual(plan["routes"], ["flash"])
        self.assertEqual(plan["targets"]["flash"]["tool_policy"], "no_local_tools")
        self.assertEqual(plan["targets"]["flash"]["missing"], ["TF_CHAT_URL", "NEBIUS_API_KEY"])
        self.assertFalse((self.cwd / ".tf-fanout").exists())

    def test_limit_and_waterfall(self):
        self.invoke("-j", "2", scenario="outage")
        steps = self.trace()
        self.assertEqual(
            [x.split()[1] for x in steps if x.endswith(" probe") and x.startswith("start")],
            ["model-1", "model-2", "model-3", "model-4", "model-5"],
        )
        active = peak = 0
        for row in steps:
            if not row.endswith(" probe"):
                self.assertEqual(row.split()[1], "model-5")
                active += 1 if row.startswith("start") else -1
                peak = max(active, peak)
        self.assertEqual((peak, active), (2, 0))
        summary = self.runfile("summary.json")
        self.assertEqual([r["status"] for r in summary["results"]], ["REVIEW"] * 3)
        self.assertEqual(self.runfile("readiness.json")["route"], "last")

    def test_preference_never_wraps(self):
        self.invoke("--prefer", "fourth", scenario="outage")
        self.assertEqual(self.trace()[:2], ["start model-4 probe", "start model-5 probe"])

    def test_pinned_failure(self):
        self.invoke("--route", "second", scenario="outage", expected=2)
        self.assertEqual(self.trace(), ["start model-2 probe"])

    def test_auth_dominates_outage(self):
        self.invoke(scenario="auth", expected=2)
        self.assertEqual(len(self.trace()), 1)

    def test_malformed_probe(self):
        self.invoke(scenario="badprobe", expected=2)
        self.assertEqual(len(self.trace()), 2)

    def test_no_replay_after_assignment(self):
        self.invoke(scenario="fail", expected=1)
        self.assertEqual(len(self.trace()), 5)
        self.assertTrue(all("model-1" in x for x in self.trace()))
        self.assertTrue(all(r["status"] == "HOLD" for r in self.runfile("summary.json")["results"]))

    def test_job_timeout_holds_only_the_stalled_job(self):
        self.invoke("-j", "1", "--job-timeout", "1.5", scenario="stall", expected=1)
        rows = self.runfile("summary.json")["results"]
        self.assertEqual([r["status"] for r in rows], ["HOLD", "REVIEW", "REVIEW"])
        self.assertEqual(rows[0]["reason"], "timeout")
        self.assertEqual(self.runfile("plan.json")["job_timeout"], 1.5)
        self.assertEqual(
            [x.split()[-1] for x in self.trace() if x.startswith("start")],
            ["probe", "a.answer.txt", "b.answer.txt", "c.answer.txt"],
        )
        self.assertFalse(list(self.cwd.glob(".tf-fanout/run-*/emergency-stop.json")))

    def test_reject_invalid_timeout(self):
        for n in ("0", "-1", "nan", "inf", "2147484"):
            self.invoke("--job-timeout", n, expected=2)
        self.assert_clean()

    def test_stop_while_active(self):
        self.invoke("-j", "1", scenario="stop", expected=1)
        rows = self.runfile("summary.json")["results"]
        self.assertEqual([r["status"] for r in rows], ["REVIEW", "NOT_STARTED", "NOT_STARTED"])
        self.assertEqual(len(self.trace()), 4)
        self.assertTrue(self.runfile("emergency-stop.json")["stopped"])

    def test_preexisting_stop(self):
        (self.cwd / ".tf-fanout").mkdir()
        (self.cwd / ".tf-fanout/STOP").touch()
        self.invoke(expected=2)
        self.assertFalse((self.cwd / "trace").exists())

    def test_tool_event_fails_audit(self):
        self.invoke(scenario="tool", expected=1)
        self.assertEqual(self.runfile("a.checks.json")["reason"], "audit_failed")

    def test_input_change(self):
        self.invoke("-j", "1", scenario="drift", expected=1)
        self.assertEqual(self.runfile("a.checks.json")["reason"], "source_changed")
        self.assertEqual(len(self.trace()), 4)

    def test_duplicate_key_on_hold(self):
        self.invoke(scenario="duplicate", expected=1)
        for row in self.runfile("summary.json")["results"]:
            self.assertEqual((row["status"], row["reason"]), ("HOLD", "invalid_evidence"))

    def test_invented_quote(self):
        self.invoke(scenario="invent", expected=1)
        self.assertEqual(self.runfile("a.checks.json")["reason"], "invalid_evidence")

    def test_dry_run_and_override(self):
        cfg = self.cwd / "tf-fanout.toml"
        cfg.write_text(cfg.read_text().replace("parallelism = 4", "parallelism = 1"))
        plan = json.loads(self.invoke("--dry-run"))
        self.assertEqual(plan["parallelism"], 1)
        self.assertIsNone(plan["job_timeout"])
        self.assertTrue(plan["targets"]["primary"]["launcher_found"])
        self.assertEqual(json.loads(self.invoke("--dry-run", "-j", "all"))["parallelism"], 3)
        self.assertFalse((self.cwd / ".tf-fanout").exists())

    def test_reject_hard_link_before_probe(self):
        os.link(self.cwd / "a.txt", self.cwd / "alias.txt")
        self.assertIn("hard link", self.invoke(expected=2))
        self.assert_clean()

    def test_reject_before_probe(self):
        for flags in (
            ("-j", "0"),
            ("--route", "missing"),
            ("--route", ""),
            ("--prefer", "last", "--route", "last"),
            ("--job", "other", "a.txt"),
        ):
            self.invoke(*flags, expected=2)
        self.assertFalse((self.cwd / "trace").exists())

    def assert_clean(self):
        self.assertFalse((self.cwd / ".tf-fanout").exists())
        self.assertFalse((self.cwd / "trace").exists())

    def write_chat_config(self):
        (self.cwd / "chat.toml").write_text(
            'default = "chat"\n[routes.chat]\nbackend = "chat"\nmodel = "test-model"\n'
            'url_env = "TF_TEST_URL"\nkey_env = "TF_TEST_KEY"\n'
        )

    def test_missing_input(self):
        out = self.invoke("--job", "d", "missing.txt", expected=2)
        self.assertEqual(out.strip(), "tf-fanout: d: input file not found: missing.txt")
        self.assert_clean()

    def test_missing_config(self):
        out = self.invoke("--config", "absent.toml", expected=2)
        self.assertEqual(out.strip(), "tf-fanout: configuration file not found: absent.toml")
        self.assert_clean()

    def test_missing_launcher(self):
        (self.cwd / "launcher.toml").write_text(
            'default = "tf"\n[routes.tf]\nbackend = "codex-tf"\nmodel = "test-model"\nprovider = "example"\n'
        )
        out = self.invoke("--config", "launcher.toml", path=str(self.cwd / "empty"), expected=2)
        self.assertEqual(out.strip(), "tf-fanout: route tf: command codex-tf not found on PATH")
        self.assert_clean()

    def test_chat_variables_unset(self):
        self.write_chat_config()
        out = self.invoke("--config", "chat.toml", path=str(self.cwd / "empty"), expected=2)
        self.assertEqual(
            out.strip(), "tf-fanout: route chat: set TF_TEST_URL and TF_TEST_KEY in the environment"
        )
        self.assert_clean()

    def test_chat_key_variable_unset(self):
        self.write_chat_config()
        out = self.invoke(
            "--config",
            "chat.toml",
            path=str(self.cwd / "empty"),
            expected=2,
            env={"TF_TEST_URL": "https://example.invalid/v1/chat/completions"},
        )
        self.assertEqual(out.strip(), "tf-fanout: route chat: set TF_TEST_KEY in the environment")
        self.assert_clean()

    def test_dry_run_offline(self):
        self.write_chat_config()
        out = self.invoke("--config", "chat.toml", "--dry-run", path=str(self.cwd / "empty"))
        self.assertEqual(json.loads(out)["routes"], ["chat"])
        self.assertEqual(json.loads(out)["targets"]["chat"]["missing"], ["TF_TEST_URL", "TF_TEST_KEY"])
        self.assert_clean()

    def test_preview_shows_bytes_and_origin_only(self):
        self.write_chat_config()
        (self.cwd / "a.txt").write_text("café", encoding="utf-8")
        for suffix, port in (("", 443), (":8443", 8443)):
            env = {
                "TF_TEST_URL": f"https://example.invalid{suffix}/hidden/chat/completions",
                "TF_TEST_KEY": "fixture",
            }
            out = self.invoke("--config", "chat.toml", "--dry-run", env=env)
            plan = json.loads(out)
            self.assertEqual(plan["inputs"]["a"], [{"path": "a.txt", "bytes": 5}])
            target = plan["targets"]["chat"]
            self.assertEqual((target["url_env"], target["key_env"]), ("TF_TEST_URL", "TF_TEST_KEY"))
            self.assertEqual(
                (target["host"], target["port"], target["missing"]), ("example.invalid", port, [])
            )
            for private in ("hidden", "fixture", "source b"):
                self.assertNotIn(private, out)
        self.assert_clean()

    def test_invalid_urls_fail_before_launch(self):
        self.write_chat_config()
        for host in ("example.invalid:0", "example.invalid:99999", "hidden@example.invalid"):
            env = {"TF_TEST_URL": f"https://{host}/hidden/chat/completions", "TF_TEST_KEY": "fixture"}
            for flags in ([], ["--dry-run"]):
                out = self.invoke("--config", "chat.toml", *flags, env=env, expected=2)
                self.assertNotIn("hidden", out)
                self.assertNotIn("fixture", out)
        self.assert_clean()
