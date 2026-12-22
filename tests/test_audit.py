"""Verify tool-free session auditing against offline, synthetic JSONL records."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from tf_fanout.config import Route
from tf_fanout.worker import audit


def record(kind, **payload):
    return {"type": kind, "payload": payload}


class AuditTests(unittest.TestCase):
    prompt = "Reply with READY."
    answer = "READY"

    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict("os.environ", {"CODEX_HOME": str(home)}))
        self.cwd = home / "work"
        self.cwd.mkdir()
        self.session = str(uuid4())
        history = home / "sessions/2026/01/01"
        history.mkdir(parents=True)
        self.file = history / f"rollout-2026-01-01T00-00-00-{self.session}.jsonl"
        self.route = Route("stock", "gpt-6.2-sol", backend="codex", provider="openai")

    def history(self):
        tools = [
            {
                "type": "namespace",
                "name": "synthetic",
                "description": "Synthetic tools",
                "tools": [
                    {
                        "type": "function",
                        "name": "lookup",
                        "description": "Look up a value",
                        "strict": True,
                        "parameters": {"type": "object", "properties": {}},
                    },
                    {
                        "type": "custom",
                        "name": "format_note",
                        "description": "Format text",
                        "format": {"type": "text"},
                    },
                ],
            }
        ]
        return {
            "meta": record(
                "session_meta",
                id=self.session,
                cwd=str(self.cwd),
                model_provider=self.route.provider,
                cli_version="0.178.0",
            ),
            "start": record("event_msg", type="task_started"),
            "tools": record(
                "response_item", type="additional_tools", id="msg_tools", role="developer", tools=tools
            ),
            "turn": record(
                "turn_context",
                cwd=str(self.cwd),
                model=self.route.model,
                effort="high",
                sandbox_policy={"type": "read-only", "network_access": False},
            ),
            "prompt": record(
                "response_item",
                type="message",
                role="user",
                content=[{"type": "input_text", "text": self.prompt}],
            ),
            "user_done": record("event_msg", type="item_completed", item={"type": "UserMessage"}),
            "config": record("response_item", type="configuration_update", reasoning={"effort": "high"}),
            "reasoning_done": record("event_msg", type="item_completed", item={"type": "Reasoning"}),
            "agent_done": record("event_msg", type="item_completed", item={"type": "AgentMessage"}),
            "answer": record(
                "response_item",
                type="message",
                role="assistant",
                content=[{"type": "output_text", "text": self.answer}],
            ),
            "usage": record("token_usage_record", model=self.route.model),
            "complete": record("event_msg", type="task_complete", last_agent_message=self.answer),
        }

    def run_audit(self, history, *, order=None, route=None):
        if order is None:
            order = history
        self.file.write_text("".join(json.dumps(history[key]) + "\n" for key in order), encoding="utf-8")
        return audit(self.session, route or self.route, self.cwd, self.prompt, self.answer)

    def test_rejects_missing_or_duplicate_session_logs(self):
        self.assertFalse(audit(self.session, self.route, self.cwd, self.prompt, self.answer))
        self.assertTrue(self.run_audit(self.history()))
        duplicate = self.file.with_name(f"rollout-copy-{self.session}.jsonl")
        duplicate.write_bytes(self.file.read_bytes())
        self.assertFalse(audit(self.session, self.route, self.cwd, self.prompt, self.answer))

    def test_accepts_stock_metadata(self):
        for omitted in (None, "tools", "config"):
            with self.subTest(omitted=omitted):
                history = self.history()
                if omitted is not None:
                    del history[omitted]
                self.assertTrue(self.run_audit(history))

    def test_accepts_previous_histories(self):
        for backend in ("codex", "codex-tf"):
            with self.subTest(backend=backend):
                route = (
                    self.route if backend == "codex" else Route("tf", self.route.model, "codex-tf", "example")
                )
                history = self.history()
                history["meta"]["payload"]["model_provider"] = route.provider
                del history["meta"]["payload"]["cli_version"], history["tools"], history["config"]
                self.assertTrue(self.run_audit(history, route=route))

    def test_rejects_malformed_metadata(self):
        cases = [
            ("tools", (), {"role": "assistant"}),
            ("tools", (), {"id": 1}),
            ("tools", (), {"tools": []}),
            ("tools", (), {"call_id": "call_synthetic"}),
            ("tools", ("tools", 0), {"type": "function"}),
            ("tools", ("tools", 0), {"name": 1}),
            ("tools", ("tools", 0), {"tools": []}),
            ("tools", ("tools", 0, "tools", 0), {"strict": "true"}),
            ("tools", ("tools", 0, "tools", 0), {"parameters": []}),
            ("tools", ("tools", 0, "tools", 1), {"format": "text"}),
            ("config", ("reasoning",), {"effort": "low"}),
            ("config", ("reasoning",), {"extra": True}),
            ("config", (), {"extra": True}),
        ]
        for key, path, fields in cases:
            with self.subTest(record=key, path=path, fields=fields):
                history = self.history()
                value = history[key]["payload"]
                for part in path:
                    value = value[part]
                value.update(fields)
                self.assertFalse(self.run_audit(history))

    def test_rejects_misordered_or_repeated_metadata(self):
        for key, before, repeat in (
            ("tools", "start", False),
            ("tools", "prompt", False),
            ("tools", "turn", True),
            ("config", "prompt", False),
            ("config", "usage", False),
            ("config", "reasoning_done", True),
        ):
            with self.subTest(record=key, before=before, repeat=repeat):
                history = self.history()
                order = list(history)
                if not repeat:
                    order.remove(key)
                order.insert(order.index(before), key)
                self.assertFalse(self.run_audit(history, order=order))

    def test_rejects_metadata_outside_stock_codex_0178(self):
        routes = (("codex-tf", "0.178.0"), ("codex", "0.177.0"), ("codex", "0.179.0"), ("codex", None))
        for key in ("tools", "config"):
            for backend, version in routes:
                with self.subTest(record=key, backend=backend, version=version):
                    route = (
                        self.route
                        if backend == "codex"
                        else Route("tf", self.route.model, "codex-tf", "example")
                    )
                    history = self.history()
                    metadata = history["meta"]["payload"]
                    metadata["model_provider"] = route.provider
                    if version is None:
                        del metadata["cli_version"]
                    else:
                        metadata["cli_version"] = version
                    del history["config" if key == "tools" else "tools"]
                    self.assertFalse(self.run_audit(history, route=route))

    def test_tool_calls_results_and_unknown_response_items_still_fail(self):
        for item in (
            None,
            {},
            {"type": "CommandExecution"},
            {"type": "McpToolCall"},
            {"type": "FileChange"},
            {"type": "Unknown"},
        ):
            with self.subTest(completed_item=item):
                history = self.history()
                history["reasoning_done"]["payload"]["item"] = item
                self.assertFalse(self.run_audit(history))
        for kind in (
            "function_call",
            "function_call_output",
            "custom_tool_call",
            "custom_tool_call_output",
            "unknown",
        ):
            with self.subTest(kind=kind):
                history = self.history()
                history["injected"] = record("response_item", type=kind, call_id="call_synthetic")
                order = list(history)
                order.remove("injected")
                order.insert(order.index("answer"), "injected")
                self.assertFalse(self.run_audit(history, order=order))

    def test_existing_audit_checks_still_fail_closed(self):
        for key, fields in (
            ("meta", {"model_provider": "different-provider"}),
            ("turn", {"model": "different-model"}),
            ("turn", {"effort": "low"}),
            ("turn", {"sandbox_policy": {"type": "workspace-write"}}),
            ("turn", {"sandbox_policy": {"type": "read-only", "network_access": True}}),
            ("usage", {"model": "different-model"}),
            ("prompt", {"content": [{"type": "input_text", "text": "Different prompt"}]}),
            ("complete", {"last_agent_message": "Different answer"}),
        ):
            with self.subTest(record=key, fields=fields):
                history = self.history()
                history[key]["payload"].update(fields)
                self.assertFalse(self.run_audit(history))
