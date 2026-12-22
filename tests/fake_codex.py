#!/usr/bin/env python3
"""Offline Codex executable with observable admission, failures and session events."""

import json
import os
import sys
import time
import uuid
from pathlib import Path

args = sys.argv
model = args[args.index("-m") + 1]
output = Path(args[args.index("-o") + 1])
prompt = sys.stdin.read()
probe = prompt.endswith("only READY.")
sid = str(uuid.uuid4())
scenario = os.getenv("SCENARIO", "")
expected_flag = "1" if Path(args[0]).name == "codex-tf" else None
if args[args.index("-s") + 1] != "read-only" or os.getenv("CODEX_TF_EVIDENCE_ONLY") != expected_flag:
    sys.exit(2)
disabled = {args[i + 1] for i, value in enumerate(args) if value == "--disable"}
required = {"shell_tool", "code_mode_host", "apps", "view_image", "plugins", "multi_agent", "multi_agent_v2"}
if not required <= disabled:
    sys.exit(2)
if 'web_search="disabled"' not in args:
    sys.exit(2)
if scenario == "servers":
    for server in ("user", "project", "profile"):
        if f"mcp_servers.{server}.enabled=false" not in args:
            sys.exit(2)
print("OpenAI Codex v1.0.0")
print("model:", model)
print("provider: example\nsandbox: read-only\nreasoning effort: high")
print("session id:", sid, flush=True)


def event(action):
    with open("trace", "a") as f:
        print(action, model, "probe" if probe else output.name, file=f)


event("start")
if probe:
    if scenario == "outage" and model != "model-5":
        print("ERROR HTTP 503")
        sys.exit(1)
    if scenario == "auth":
        print("ERROR HTTP 503 could not initialize credential")
        sys.exit(1)
    answer = "READY" if scenario != "badprobe" else "OK"
else:
    if scenario == "fail":
        print("ERROR HTTP 429")
        sys.exit(1)
    if scenario == "stop":
        Path(".tf-fanout/STOP").touch()
    if scenario == "drift":
        Path("a.txt").write_text("changed")
    if scenario == "outage":
        # Keep the first job active until another has started, even on slow CI hosts.
        Path(output.name + ".ready").touch()
        deadline = time.monotonic() + 8
        while len(list(Path.cwd().glob("*.answer.txt.ready"))) < 2:
            if time.monotonic() > deadline:
                sys.exit(2)
            time.sleep(0.01)
    if scenario == "stall" and output.name == "a.answer.txt":
        time.sleep(30)
    payload = json.loads(prompt.split("\n")[-1])
    quotes = [
        {"source": k, "quote": "wrong" if scenario == "invent" else v} for k, v in payload["sources"].items()
    ]
    answer = json.dumps({"answer": "ok", "evidence": quotes})
    if "editable" in payload:
        target = "../outside" if scenario == "escape" else payload["editable"]
        patch = f"--- {target}\n+++ {target}\n@@ -1 +1 @@\n-TIMEOUT = 10\n+TIMEOUT = 20\n"
        answer = json.dumps({"answer": "changed default", "evidence": quotes, "patch": patch})
    if scenario == "duplicate":
        answer = '{"answer":"conflicting",' + answer[1:]
    if scenario == "missing":
        assert "insufficient_evidence" in prompt
        answer = '{"status":"insufficient_evidence"}'
    if scenario == "negative":
        answer = json.dumps({"answer": "No CLOSE row in these files.", "evidence": quotes})
    if scenario == "success":
        rows = [line for line in payload["sources"]["S1"].splitlines() if " POSTED " in line]
        total = sum(int(row.split()[-1]) for row in rows)
        answer = json.dumps({"answer": str(total), "evidence": [{"source": "S1", "quote": r} for r in rows]})
output.write_text(answer, encoding="utf-8")
home = Path(os.environ["CODEX_HOME"]) / "sessions/2026/01/01"
home.mkdir(parents=True, exist_ok=True)
cwd = str(Path.cwd())
with (home / f"test-{sid}.jsonl").open("w") as f:

    def record(kind, **data):
        print(json.dumps({"type": kind, "payload": data}), file=f)

    record("session_meta", id=sid, model_provider="example", cwd=cwd)
    record("event_msg", type="task_started")
    record("turn_context", model=model, effort="high", cwd=cwd, sandbox_policy={"type": "read-only"})
    record("response_item", type="message", role="user", content=[{"text": prompt}])
    if not probe and scenario == "tool":
        record("response_item", type="function_call")
    usage = {}
    if scenario in ("outage", "invent", "tool"):
        usage = dict(
            input_tokens=10,
            cached_input_tokens=4,
            output_tokens=7,
            reasoning_output_tokens=3,
            total_tokens=17,
            detail="private",
        )
    record("token_usage_record", model=model, usage=usage)
    record("event_msg", type="task_complete", last_agent_message=answer)
event("end")
