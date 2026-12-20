"""Run paid solo and fan-out comparisons on synthetic retrieval traces."""

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = {"sol": "gpt-6.2-sol", "astra": "gpt-6.3-astra", "fable": "claude-fable-5-2"}
FIELDS = "size pair arm seconds correct held frontier_in frontier_out worker_in worker_out frontier_cached worker_cached".split()
GOAL = (
    "For the requested account, find its single current policy in Retrieved. "
    "Does its retention equal Expected? Ignore archived policies. "
    "Give the answer and quote the entire current policy line verbatim."
)
FORMAT = (
    "Use only the data below, no tools, file access, network, SSH, delegation or writes. "
    "Return only a JSON object keyed by trace ID. For each trace give the exact current "
    "policy line and whether it matches Expected, like "
    '{"r1":{"line":"...","match":true}}. Use null if unavailable.'
)


def traces(long=False):
    scale = 10 if long else 1
    count = 60 * scale
    for i, days in enumerate((90, 30, 60, 90, 60, 30), 1):
        account = f"org-{710 + i}"
        target = f"{account} current audit retention = {days} days"
        lines = [f"org-{800 + j} current audit retention = {(j % 3 + 1) * 30} days" for j in range(count)]
        old = 30 if days == 60 else 60
        lines.insert(7 * i * scale, f"{account} archived audit retention = {old} days")
        lines.insert(((51 - 13 * i) * scale) % (count + 1), target)
        header = f"Account: {account}\nExpected: 60 days\nRetrieved:\n"
        yield f"r{i}", header + "\n".join(lines), {"line": target, "match": days == 60}


def check_stop(dest, root=None):
    # A HOLD can arrive after the last job starts. Check before each new paid step.
    for marker in (
        *(path / "STOP" for path in {dest, root} if path),
        *dest.glob("*/.tf-fanout/STOP"),
        *dest.glob("*/.tf-fanout/run-*/emergency-stop.json"),
    ):
        if marker.exists() or marker.is_symlink():
            raise RuntimeError("Benchmark stopped. Inspect the existing run.")


def workers(folder, inputs, root=None):
    cmd = [
        sys.executable,
        "-m",
        "tf_fanout",
        "--config",
        str(ROOT / "examples/token-factory.toml"),
        "--route",
        "flash",
        "-j",
        "4",
        "--export-usage",
        "--job-timeout",
        "120",
        "--goal",
        GOAL,
    ]
    for key in inputs:
        cmd.extend(["--job", key, key + ".txt"])
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONSAFEPATH="1")
    check_stop(folder.parent, root)
    code = subprocess.run(cmd, cwd=folder, env=env, stdin=subprocess.DEVNULL).returncode
    check_stop(folder.parent, root)
    if code not in (0, 1):
        raise RuntimeError("Batch interrupted or failed before completion")
    (run,) = (folder / ".tf-fanout").glob("run-*")
    header, *calls = map(json.loads, (run / "usage.jsonl").read_text().splitlines())
    if not header["complete"] or len(calls) != len(inputs) + 1:
        raise ValueError("Incomplete batch")
    results = json.loads((run / "summary.json").read_bytes())["results"]
    if any(r["status"] not in ("REVIEW", "HOLD") for r in results):
        raise ValueError("Dispatch stopped")
    evidence = {
        r["job"]: json.loads((run / (r["job"] + ".answer.txt")).read_bytes())
        for r in results
        if r["status"] == "REVIEW"
    }
    if any(r[k] is None for r in calls for k in ("input", "output")):
        raise ValueError("Missing worker usage. Retain this run and report the gap.")
    totals = [sum(r[k] for r in calls) for k in ("input", "output")]
    cached = None if any(r.get("cached") is None for r in calls) else sum(r["cached"] for r in calls)
    return evidence, totals, cached, len(inputs) - len(evidence)


def invoke(folder, cmd, prompt, filename, root):
    env = os.environ.copy()
    for key in ("NEBIUS_API_KEY", "TF_CHAT_URL"):
        env.pop(key, None)
    check_stop(folder.parent, root)
    path = folder / filename
    with path.open("xb") as out:
        subprocess.run(cmd, cwd=folder, input=prompt.encode(), stdout=out, check=True, timeout=180, env=env)
    return path


def fable(folder, prompt, root):
    cmd = [
        "claude",
        "-p",
        "--model",
        MODELS["fable"],
        "--effort",
        "high",
        "--output-format",
        "json",
        "--no-session-persistence",
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--mcp-config",
        '{"mcpServers":{}}',
        "--permission-mode",
        "dontAsk",
        "--tools",
        "",
    ]
    result = json.loads(invoke(folder, cmd, prompt, "claude.json", root).read_bytes())
    if (
        result["is_error"]
        or result["subtype"] != "success"
        or result["num_turns"] != 1
        or result.get("permission_denials")
        or set(result["modelUsage"]) != {MODELS["fable"]}
    ):
        raise ValueError("Unexpected Claude Code turn or model")
    usage = result["usage"]
    writes = usage["cache_creation_input_tokens"]
    hits = usage["cache_read_input_tokens"]
    total = usage["input_tokens"] + writes + hits
    return result["result"], total, usage["output_tokens"], hits, writes, result["total_cost_usd"]


def codex(folder, prompt, model, effort, root):
    cmd = [
        "codex",
        "exec",
        "--ignore-user-config",
        "--skip-git-repo-check",
        "--ephemeral",
        "--json",
        "-s",
        "read-only",
        "-m",
        MODELS[model],
        "-c",
        f'model_reasoning_effort="{effort}"',
        "-",
    ]
    path = invoke(folder, cmd, prompt, "events.jsonl", root)
    events = [json.loads(s) for s in path.read_bytes().splitlines()]
    (item,) = [e["item"] for e in events if e["type"] == "item.completed"]
    (usage,) = [e["usage"] for e in events if e["type"] == "turn.completed"]
    if item["type"] != "agent_message" or any(
        e["type"] == "item.started" and e["item"]["type"] != "agent_message" for e in events
    ):
        raise ValueError("Unexpected coordinator activity")
    return (
        item["text"],
        usage["input_tokens"],
        usage["output_tokens"],
        usage.get("cached_input_tokens"),
        usage.get("cache_write_input_tokens"),
        None,
    )


def coordinator(folder, data, model="sol", effort="medium", root=None):
    prompt = GOAL + "\n" + FORMAT + "\n" + json.dumps(data)
    text, *usage = (
        fable(folder, prompt, root) if model == "fable" else codex(folder, prompt, model, effort, root)
    )
    try:
        reply = json.loads(text)
    except ValueError:
        reply = {}
    return reply, *usage


def score(reply, expected, eligible):
    if not isinstance(reply, dict):
        return 0
    return sum(
        key in eligible and reply.get(key) == truth and type(reply[key]["match"]) is bool
        for key, truth in expected.items()
    )


def schedule(high, medium, long):
    if not high:
        yield "", medium, long
        return
    for series in ("initial", "repeat"):
        for big, order in ((False, ("fable", "astra", "sol")), (True, ("sol", "fable", "astra"))):
            for model in order if series == "initial" else reversed(order):
                if high in ("all", model):
                    yield series, model, big


def main(dest, long=False, *, high=None, medium="sol"):
    dest = dest.resolve()
    if dest.is_relative_to(ROOT):
        raise ValueError("Choose a fresh output directory outside the checkout")
    if os.getenv("TF_CHAT_URL") != "https://api.tokenfactory.nebius.com/v1/chat/completions":
        raise ValueError("Source examples/token-factory.sh first")
    if not os.getenv("NEBIUS_API_KEY"):
        raise ValueError("Missing NEBIUS_API_KEY")
    if high and long:
        raise ValueError("--high already runs both sizes. Omit --long")
    runs = list(schedule(high, medium, long))
    for cli in {"claude" if m == "fable" else "codex" for _, m, _ in runs}:
        if not shutil.which(cli):
            raise ValueError(f"Missing coordinator CLI: {cli}")
    dest.mkdir(mode=0o700)
    settings = {"effort": "high" if high else "medium", "models": {m: MODELS[m] for _, m, _ in runs}}
    (dest / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    with (dest / "pairs.csv").open("x", newline="") as stream:
        csvout = csv.writer(stream, lineterminator="\n")
        csvout.writerow(
            FIELDS + (["series", "model", "effort", "frontier_write", "claude_usd"] if high else [])
        )
        for series, model, big in runs:
            check_stop(dest)
            batch = dest
            if high:
                batch = dest / f"{series}-{'long' if big else 'short'}-{model}"
                batch.mkdir()
            for row in run_series(batch, big, model, series, dest):
                csvout.writerow(row)
                stream.flush()
                print(row, flush=True)


def run_series(dest, long, model, series, root):
    cases = list(traces(long))
    inputs = {k: text for k, text, _ in cases}
    expected = {k: truth for k, _, truth in cases}
    effort = "high" if series else "medium"
    for n, arm in enumerate(("solo", "fanout", "fanout", "solo", "solo", "fanout")):
        pair = n // 2 + 1
        folder = dest / f"{pair}-{arm}"
        folder.mkdir()
        for key, text in inputs.items():
            (folder / (key + ".txt")).write_text(text)
        start = time.monotonic()
        data, tokens, cached, held = (
            workers(folder, inputs, root) if arm == "fanout" else (inputs, [0, 0], 0, 0)
        )
        if series and cached is None:
            raise ValueError("Missing worker cache usage for High pricing. Inspect the partial run.")
        reply, inp, out, hits, writes, price = coordinator(folder, data, model, effort, root)
        elapsed = round(time.monotonic() - start, 3)
        if series:
            if None in (inp, out, hits, writes) or (model == "fable" and not price):
                raise ValueError("Missing coordinator usage for High pricing. Inspect the partial run.")
            if model != "fable" and (writes != 0 or inp > 272_000):
                raise ValueError("Outside the measured Codex pricing tier. Inspect the partial run.")
        row = [
            "long" if long else "short",
            pair,
            arm,
            elapsed,
            score(reply, expected, data),
            held,
            inp,
            out,
            *tokens,
            hits,
            cached,
        ]
        if series:
            row.extend([series, MODELS[model], effort, writes, price])
        yield row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--medium", choices=["sol", "astra"], default="sol", help="Three pairs, one size (default: sol)"
    )
    modes.add_argument(
        "--high",
        choices=[*MODELS, "all"],
        help="Both sizes, six pairs per size. Up to 84 paid worker requests per model",
    )
    parser.add_argument("--long", action="store_true", help="Use 600 unrelated rows instead of 60")
    args = parser.parse_args()
    main(args.dest, args.long, high=args.high, medium=args.medium)
