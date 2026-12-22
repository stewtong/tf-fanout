"""Launch one local process. Never send a job to a second route."""

import json
import os
import re
import signal
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from . import guard
from .chat import TRANSIENT, counts
from .jobs import unique_fields


@dataclass
class Result:
    reason: str
    session: str | None = None
    fallback: bool = False
    digest: str | None = None
    usage: dict | None = None


def _named_schema(item):
    return (
        isinstance(item, dict)
        and isinstance(item.get("name"), str)
        and bool(item["name"].strip())
        and isinstance(item.get("description"), str)
    )


def _tool_schema(tool):
    if not _named_schema(tool):
        return False
    if tool.get("type") == "function":
        return (
            set(tool) == {"type", "name", "description", "strict", "parameters"}
            and isinstance(tool["strict"], bool)
            and isinstance(tool["parameters"], dict)
        )
    return (
        tool.get("type") == "custom"
        and set(tool) == {"type", "name", "description", "format"}
        and isinstance(tool["format"], dict)
    )


def _tool_declarations(item):
    """Codex 0.178.0 advertises developer namespaces before the turn, without calling tools."""
    if (
        set(item) != {"type", "id", "role", "tools"}
        or item["role"] != "developer"
        or not isinstance(item["id"], str)
        or not item["id"].strip()
        or not isinstance(item["tools"], list)
        or not item["tools"]
    ):
        return False
    for namespace in item["tools"]:
        if (
            not _named_schema(namespace)
            or set(namespace) != {"type", "name", "description", "tools"}
            or namespace["type"] != "namespace"
            or not isinstance(namespace["tools"], list)
            or not namespace["tools"]
            or not all(map(_tool_schema, namespace["tools"]))
        ):
            return False
    return True


def audit(session, route, cwd, prompt, answer, usage=None):
    """Require a single tool-free turn and exact agreement with the recorded result."""
    root = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "sessions"
    try:
        (file,) = root.glob(f"*/*/*/*-{session}.jsonl")
        kinds = []
        delivered = False
        optional = set()
        with file.open(encoding="utf-8") as events:
            for line in events:
                row = json.loads(line, object_pairs_hook=unique_fields)
                kind, p = row["type"], row["payload"]
                if kind == "session_meta":
                    if (
                        p["id"] != session
                        or p["model_provider"] != route.provider
                        or Path(p["cwd"]).resolve() != cwd
                    ):
                        return False
                    kinds.append("meta")
                    if route.backend == "codex" and p.get("cli_version") == "0.178.0":
                        optional = {"additional_tools", "configuration_update"}
                elif kind == "turn_context":
                    policy = p["sandbox_policy"]
                    if (
                        p["model"] != route.model
                        or p["effort"] != "high"
                        or Path(p["cwd"]).resolve() != cwd
                        or policy["type"] != "read-only"
                        or policy.get("network_access")
                    ):
                        return False
                    kinds.append("turn")
                elif kind == "token_usage_record":
                    if p["model"] != route.model:
                        return False
                    reported = p.get("usage")
                    kinds.append("usage")
                elif kind == "response_item":
                    if p["type"] in optional:
                        optional.remove(p["type"])
                        if p["type"] == "additional_tools":
                            if kinds != ["meta", "start"] or delivered or not _tool_declarations(p):
                                return False
                        elif (
                            kinds != ["meta", "start", "turn"]
                            or not delivered
                            or p != {"type": "configuration_update", "reasoning": {"effort": "high"}}
                        ):
                            return False
                        continue
                    if p["type"] not in ("message", "reasoning"):
                        return False
                    if p["type"] == "reasoning" or p.get("role") == "assistant":
                        optional.clear()
                    if p.get("role") == "user":
                        delivered |= any(t.get("text", "").strip() == prompt.strip() for t in p["content"])
                elif kind == "event_msg":
                    event = p["type"]
                    if event == "task_started":
                        kinds.append("start")
                    elif event == "task_complete":
                        if p["last_agent_message"].strip() != answer.strip():
                            return False
                        kinds.append("complete")
                    elif event == "item_completed":
                        item = p["item"]["type"]
                        if item not in ("UserMessage", "Reasoning", "AgentMessage"):
                            return False
                        if item != "UserMessage":
                            optional.clear()
                    elif event not in ("thread_settings_applied", "token_count"):
                        return False
                elif kind != "world_state":
                    return False
        valid = delivered and kinds == ["meta", "start", "turn", "usage", "complete"]
        if valid and usage is not None:
            usage.update(counts(reported))
        return valid
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        return False


def codex_failure(log, timed_out):
    if re.search(
        r"credential|unauthorized|forbidden|permission denied|operation not permitted|"
        r"invalid (model|config|api key)|authentication|\bmcp\b.*(fail|timeout|error)|"
        r"\b(401|403)\b",
        log,
        re.I,
    ):
        return Result("configuration_or_access")
    statuses = re.findall(r"\b(?:HTTP(?:/\d(?:\.\d)?)?|status(?: code)?)[: =]+([45]\d\d)\b", log, re.I)
    if any(int(code) not in TRANSIENT for code in statuses):
        return Result("rejected")
    if timed_out:
        return Result("timeout", fallback=True)
    if statuses:
        return Result("http_" + statuses[-1], fallback=True)
    if re.search(
        r"(?im)^.*(?:error|reconnecting).*?(?:rate limit|service unavailable|"
        r"request timeout|connection refused|too many requests|timed out)",
        log,
    ):
        return Result("unavailable", fallback=True)
    return Result("launcher_failed")


def codex_controls(route, root):
    """Restrict the worker process only. Keep provider selection and the session audit intact."""
    flags = ["-c", 'web_search="disabled"']
    for feature in (
        "shell_tool",
        "code_mode_host",
        "apps",
        "plugins",
        "view_image",
        "multi_agent",
        "multi_agent_v2",
    ):
        flags.extend(["--disable", feature])

    # An empty mcp_servers table merges with configured entries. Disable each named server.
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    paths = [home / "config.toml"]
    project = next((p for p in (root, *root.parents) if (p / ".git").exists()), root)
    for directory in (root, *root.parents):
        paths.append(directory / ".codex/config.toml")
        if directory == project:
            break
    profile = "codex-tf" if route.backend == "codex-tf" else route.profile
    if profile:
        paths.append(home / f"{profile}.config.toml")
    servers = set()
    for path in paths:
        try:
            if path.parent.is_symlink() or path.is_symlink() or (path.exists() and not path.is_file()):
                raise ValueError
            with path.open("rb") as stream:
                table = tomllib.load(stream).get("mcp_servers", {})
            if not isinstance(table, dict) or any(not re.fullmatch(r"[A-Za-z0-9_-]+", k) for k in table):
                raise ValueError
            servers.update(table)
        except FileNotFoundError:
            continue
        except (ValueError, OSError, RecursionError):
            raise ValueError("cannot determine Codex worker MCP settings") from None
    for name in sorted(servers):
        flags.extend(["-c", f"mcp_servers.{name}.enabled=false"])
    return flags


def command(route, output, root):
    if route.backend == "chat":
        return [
            sys.executable,
            "-I",
            str(Path(__file__).with_name("chat.py")),
            str(output),
            route.model,
            route.url_env,
            route.key_env,
        ]
    args = [route.backend]
    if route.profile:
        args += ["--profile", route.profile]
    return [
        *args,
        "-m",
        route.model,
        *codex_controls(route, root),
        "-c",
        'model_reasoning_effort="high"',
        "exec",
        "--skip-git-repo-check",
        "--color",
        "never",
        "-s",
        "read-only",
        "-o",
        str(output),
        "-",
    ]


def launch(root, route, output, prompt, stopped, *, timeout=None, job=None):
    env = os.environ.copy()
    if route.backend == "codex-tf":
        env["CODEX_TF_EVIDENCE_ONLY"] = "1"
    try:
        with guard.admit(root, on_stop=lambda exc: stopped.set()):
            if stopped.is_set():
                raise guard.EmergencyStop("batch stopped")
            if job and not all(s.unchanged() for s in job.sources.values()):
                raise guard.EmergencyStop("source changed before launch")
            try:
                proc = subprocess.Popen(
                    command(route, output, root),
                    cwd=root,
                    env=env,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    start_new_session=timeout is not None,
                )
            except OSError as exc:
                raise guard.EmergencyStop("cannot start worker process") from exc
    except guard.EmergencyStop:
        stopped.set()
        raise
    timed_out = False
    with proc:
        try:
            raw, _ = proc.communicate(prompt.encode(), timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            # A detached helper may hold the pipe open. Never wait for EOF after the deadline.
            timed_out = True
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raw = exc.output or b""
    log = raw.decode(errors="replace")
    if route.backend == "chat":
        if timed_out:
            return Result("timeout", fallback=job is None)
        reason, _, data = log.strip().partition("\n")
        try:
            usage = json.loads(data, object_pairs_hook=unique_fields) if data else {}
            if not isinstance(usage, dict) or any(
                v is not None and type(v) is not int for v in usage.values()
            ):
                return Result("invalid_response")
        except ValueError:
            return Result("invalid_response")
        allowed = {"timeout", "unavailable"} | {f"http_{code}" for code in TRANSIENT}
        if reason in allowed:
            return Result(reason, fallback=job is None)
        if re.fullmatch(r"http_[45][0-9]{2}", reason):
            return Result(reason)
        if reason in {"configuration", "rejected", "invalid_response", "configuration_or_protocol"}:
            return Result(reason, usage=usage)
        if proc.returncode or reason != "ok" or not output.is_file():
            return Result("invalid_response")
        return Result("ok", digest=sha256(output.read_bytes()).hexdigest(), usage=usage)

    banner = log.split("\nuser\n", 1)[0]
    fields = {}
    for line in banner.splitlines():
        match = re.fullmatch(r"(model|provider|sandbox|session id|reasoning effort): (\S+)", line.strip())
        if match:
            fields[match[1]] = match[2]
        if "session id" in fields:
            break
    sid = fields.get("session id", "")
    if timed_out and job is not None:
        return Result("timeout", sid if re.fullmatch(r"[0-9a-fA-F-]{36}", sid) else None)
    if (
        not re.fullmatch(r"[0-9a-fA-F-]{36}", sid)
        or "OpenAI Codex v" not in banner
        or fields.get("model") != route.model
        or fields.get("provider") != route.provider
        or fields.get("sandbox") != "read-only"
        or fields.get("reasoning effort") != "high"
    ):
        return Result("unverified_launcher")
    if proc.returncode or timed_out:
        failure = codex_failure(log, timed_out) if job is None else Result("worker_failed")
        failure.session = sid
        return failure
    if not output.is_file():
        return Result("missing_answer", sid)
    answer = output.read_bytes()
    usage = {}
    if not audit(sid, route, root, prompt, answer.decode(), usage):
        return Result("audit_failed", sid)
    return Result("ok", sid, digest=sha256(answer).hexdigest(), usage=usage)
