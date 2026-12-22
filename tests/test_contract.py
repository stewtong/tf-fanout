import contextlib
import io
import json
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from tf_fanout import chat, cli, config, guard, jobs, worker


class ContractTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / "one").write_text("first")
        (self.root / "two").write_text("second")

    def test_export_error_preserves_primary_failure(self):
        cfg = self.root / "batch.toml"
        cfg.write_text('default="test"\n[routes.test]\nbackend="codex"\nmodel="demo"\nprovider="example"\n')
        args = ["--config", str(cfg), "--goal", "read", "--job", "first", "one", "--export-usage"]
        with (
            contextlib.chdir(self.root),
            contextlib.redirect_stdout(io.StringIO()),
            patch.object(cli, "target", return_value={}),
            patch.object(guard, "check"),
            patch.object(cli, "select", return_value=config.load(cfg).routes["test"]),
            patch.object(cli.Export, "write", side_effect=OSError("private")),
            patch.object(
                cli,
                "dispatch",
                side_effect=[[dict(status="REVIEW")], [dict(status="HOLD")], KeyboardInterrupt],
            ),
        ):
            for expected in (2, 1, 130):
                with contextlib.redirect_stderr(io.StringIO()) as errors:
                    self.assertEqual(cli.main(args), expected)
                self.assertIn("usage export failed", errors.getvalue())
                self.assertNotIn("private", errors.getvalue())
        self.assertEqual(len(list(self.root.glob(".tf-fanout/run-*/summary.json"))), 2)

    def test_per_call_counts(self):
        usage = dict(
            prompt_tokens=50,
            completion_tokens=8,
            total_tokens=58,
            completion_tokens_details={"reasoning_tokens": 3},
        )
        self.assertEqual(chat.counts(usage, True), dict(input=50, output=8, cached=None, writes=None))
        for hit, expected in [(4, 4), (0, 0), (51, None), (False, None)]:
            usage["prompt_tokens_details"] = {"cached_tokens": hit}
            self.assertEqual(chat.counts(usage, True)["cached"], expected)
        for bad in ({"prompt_tokens": False}, {"total_tokens": 57}, {"completion_tokens": -1}):
            self.assertEqual(chat.counts(usage | bad, True), {})

    def test_require_all_sources(self):
        (job,) = jobs.prepare(self.root, [["j", "one", "two"]])
        obj = {"answer": "result", "evidence": [{"source": "S1", "quote": "first"}]}
        self.assertFalse(job.validate(json.dumps(obj)))
        obj["evidence"].append({"source": "S2", "quote": "second"})
        self.assertTrue(job.validate(json.dumps(obj)))
        for invalid in ["truncated", "null", "[]", '{"answer":"OK","evidence":[{}]}']:
            self.assertFalse(job.validate(invalid))
        for evidence in (None, [], obj["evidence"][1:], [{"source": "S1"}]):
            self.assertFalse(job.validate(json.dumps({"answer": "absent", "evidence": evidence})))
        self.assertFalse(job.validate('{"status":"insufficient_evidence"}'))

    def test_optional_gap_belongs_in_the_answer(self):
        (self.root / "one").write_text("Signed count: 12")
        (job,) = jobs.prepare(self.root, [["j", "one"]])
        prompt = job.prompt("Report the signed count.", "Initials are optional.")
        self.assertIn("If only optional details are missing", prompt)
        self.assertIn("give the result and note the gaps in the answer field", prompt)
        evidence = [{"source": "S1", "quote": "Signed count: 12"}]
        reply = {"answer": "The signed count is 12. No initials are listed.", "evidence": evidence}
        self.assertTrue(job.validate(json.dumps(reply)))
        self.assertFalse(job.validate(json.dumps(reply | {"missing": "initials"})))

    def test_complete_but_in_source_text(self):
        text = "Review is complete but settlement is pending."
        (self.root / "one").write_text(text)
        (job,) = jobs.prepare(self.root, [["j", "one"]])
        reply = {"answer": text, "evidence": [{"source": "S1", "quote": text}]}
        self.assertTrue(job.validate(json.dumps(reply)))

    def test_reject_hard_links_before_and_after_preparation(self):
        (job,) = jobs.prepare(self.root, [["job", "one"]])
        os.link(self.root / "one", self.root / "hard")
        self.assertFalse(job.sources["S1"].unchanged())
        for name in ("one", "hard"):
            with self.assertRaisesRegex(ValueError, "hard link"):
                jobs.prepare(self.root, [["job", name]])

    def test_reject_indirection_and_protected_inputs(self):
        (self.root / "soft").symlink_to("one")
        for leaf in [".env.local", "private.pem", "binary", "big"]:
            (self.root / leaf).write_text("data")
        (self.root / "big").write_bytes(b"x" * jobs.MAX_BYTES)
        (self.root / "binary").write_bytes(b"\x00")
        for leaf in (
            "soft",
            ".env.local",
            "private.pem",
            "binary",
            "big",
            "../outside",
            str(self.root / "two"),
        ):
            with self.assertRaises(ValueError, msg=leaf):
                jobs.prepare(self.root, [["job", "one", leaf]])

    def test_input_boundaries(self):
        nested = self.root / "project"
        nested.mkdir()
        for name in ("../one", ".env", "sample.pem"):
            if not name.startswith(".."):
                (nested / name).write_text("synthetic")
            with self.subTest(name=name), self.assertRaises(ValueError):
                jobs.prepare(nested, [["j", name]])
        for size in (jobs.MAX_BYTES, jobs.MAX_BYTES + 1):
            (nested / "sample").write_bytes(b"x" * size)
            if size == jobs.MAX_BYTES:
                jobs.prepare(nested, [["j", "sample"]])
            else:
                with self.assertRaises(ValueError):
                    jobs.prepare(nested, [["j", "sample"]])

    def test_duplicate_fields_are_ambiguous(self):
        (job,) = jobs.prepare(self.root, [["j", "one"]])
        for raw in (
            '{"answer":"no","answer":"yes","evidence":[{"source":"S1","quote":"first"}]}',
            '{"answer":"yes","evidence":[{"source":"S1","quote":"missing","quote":"first"}]}',
        ):
            self.assertFalse(job.validate(raw))

    def test_strict_configuration(self):
        file = self.root / "config.toml"
        for option in ("parallelism=0", "parallelism=true", "probe_seconds=91", "unknown=1"):
            file.write_text(
                'default="a"\n' + option + '\n[routes.a]\nbackend="codex"\nprovider="example"\nmodel="m"'
            )
            with self.assertRaises(ValueError):
                config.load(file)
        with self.assertRaises(ValueError):
            config.parse_route("a", {"backend": "chat", "key": "never-inline", "model": "m"})

    def test_explicit_backend_and_provider(self):
        for fields in (
            {},
            {"backend": "codex"},
            {"backend": "codex-tf"},
            {"backend": "codex-tf", "provider": "bad name"},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                config.parse_route("a", {"model": "m", **fields})
        route = config.parse_route("a", {"backend": "codex-tf", "model": "m", "provider": "example"})
        self.assertEqual(route.provider, "example")

    def test_starter_configs(self):
        root = Path(__file__).resolve().parents[1]
        starter = config.load(root / "tf-fanout.toml")
        self.assertEqual(starter, config.load(root / "examples/token-factory.toml"))
        (route,) = starter.choices()
        self.assertEqual(
            (route.name, route.backend, route.url_env, route.key_env),
            ("flash", "chat", "TF_CHAT_URL", "NEBIUS_API_KEY"),
        )
        fallback = config.load(root / "examples/fallback.toml")
        self.assertEqual([r.name for r in fallback.choices()], ["primary", "backup"])

    def test_provider_examples(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        chain = config.load(examples / "cross-provider-fallback.toml")
        self.assertEqual([r.name for r in chain.choices()], ["flash", "openrouter", "fireworks"])
        single = [
            config.load(examples / f"{name}.toml").choices()[0]
            for name in ("token-factory", "openrouter", "fireworks")
        ]
        self.assertEqual(chain.choices(), single)
        self.assertEqual(len({r.key_env for r in single}), 3)
        self.assertEqual(len({r.url_env for r in single}), 3)
        self.assertEqual(chain.choices(prefer="openrouter"), single[1:])
        self.assertEqual(chain.choices(route="openrouter"), single[1:2])

    def test_codex_profile(self):
        route = config.parse_route(
            "blue", {"backend": "codex", "profile": "blue", "provider": "example", "model": "m"}
        )
        (self.root / ".git").mkdir()
        (self.root / ".codex").mkdir()
        (self.root / ".codex/config.toml").write_text("[mcp_servers.parent]")
        child = self.root / "nested"
        child.mkdir()
        with patch.dict(os.environ, {"CODEX_HOME": str(self.root)}):
            args = worker.command(route, self.root / "output", child)
        self.assertIn("mcp_servers.parent.enabled=false", args)
        self.assertEqual(args[:5], ["codex", "--profile", "blue", "-m", "m"])
        self.assertEqual(args[-1], "-")

    def test_probe_policy(self):
        for log in ["HTTP 400", "error HTTP 403 HTTP 503", "MCP timed out", "model error"]:
            self.assertFalse(worker.codex_failure(log, False).fallback)
        for log in ["error: status 429", "HTTP/1.1 503", "ERROR service unavailable"]:
            self.assertTrue(worker.codex_failure(log, False).fallback)
        self.assertTrue(worker.codex_failure("", True).fallback)
        self.assertFalse(worker.codex_failure("permission denied", True).fallback)

    def test_resource_stop(self):
        with self.assertRaises(guard.EmergencyStop):
            guard._pids(90, 100, 3)
        with self.assertRaises(guard.EmergencyStop):
            guard._memory(1, 2**30)

    @patch.dict(
        os.environ, {"TEST_URL": "https://example.invalid/v1/chat/completions", "TEST_KEY": "fixture"}
    )
    @patch("tf_fanout.chat.http.client.HTTPSConnection")
    def test_chat_transport(self, connection):
        conn = connection.return_value
        response = conn.getresponse.return_value

        def send():
            return chat.request("m", "TEST_URL", "TEST_KEY", "task")

        response.status = 200
        choice = {"finish_reason": "stop", "message": {"content": "ok", "role": "assistant"}}
        response.read.return_value = json.dumps({"choices": [choice]}).encode()
        self.assertEqual(send(), ("ok", "ok"))
        self.assertEqual(json.loads(conn.request.call_args.args[2])["model"], "m")
        response.read.reset_mock()
        cases = [(302, "rejected")] + [(n, f"http_{n}") for n in (400, 401, 403, 404, 429, 503)]
        for status, category in cases:
            response.status = status
            self.assertEqual(send(), (category, None))
        response.read.assert_not_called()
        self.assertEqual(connection.call_count, 1 + len(cases))
        connection.reset_mock()
        for host in ("http://example.invalid", "https://example.invalid:0"):
            os.environ["TEST_URL"] = host + "/v1/chat/completions"
            self.assertEqual(send(), ("configuration", None))
        connection.assert_not_called()

    @patch.dict(os.environ, {"TEST_KEY": "fixture"})
    @patch("tf_fanout.chat.http.client.HTTPSConnection")
    def test_ipv6_ports(self, connection):
        connection.return_value.getresponse.return_value.status = 429
        for suffix, port in (("", 443), (":8443", 8443)):
            os.environ["TEST_URL"] = f"https://[::1]{suffix}/v1/chat/completions"
            chat.request("m", "TEST_URL", "TEST_KEY", "task")
            connection.assert_called_with("::1", port, timeout=600)

    @patch("tf_fanout.worker.subprocess.Popen")
    @patch("tf_fanout.guard.check")
    @patch("tf_fanout.worker.os.killpg")
    def test_timeout_does_not_wait_for_pipe_eof(self, killpg, check, popen):
        proc = popen.return_value
        proc.communicate.side_effect = subprocess.TimeoutExpired("example", 1)
        route = config.Route("demo", "example", backend="chat")
        (job,) = jobs.prepare(self.root, [["j", "one"]])
        result = worker.launch(
            self.root, route, self.root / "out", "ask", threading.Event(), job=job, timeout=1
        )
        self.assertEqual((result.reason, result.fallback), ("timeout", False))
        killpg.assert_called_once()
        proc.communicate.assert_called_once()

    @patch("tf_fanout.worker.subprocess.Popen")
    @patch("tf_fanout.guard.check")
    def test_only_probes_can_fall_back(self, check, popen):
        route = config.Route("demo", "example", backend="chat")
        (job,) = jobs.prepare(self.root, [["j", "one"]])
        transient = (b"http_429", b"http_503", b"unavailable", b"timeout")
        for failure in (*transient, b"http_400", b"http_401", b"http_403", b"http_404", b"http_501"):
            popen.return_value.communicate.return_value = (failure, None)
            for task in (None, job):
                result = worker.launch(
                    self.root, route, self.root / "reply", "ask", threading.Event(), job=task
                )
                self.assertEqual(result.reason, failure.decode())
                self.assertEqual(result.fallback, task is None and failure in transient)
