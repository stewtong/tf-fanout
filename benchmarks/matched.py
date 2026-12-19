"""Run three paid comparisons on synthetic retrieval traces, outside the checkout."""

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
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


def check_stop(dest):
    # A HOLD can arrive after the last job starts. Check before each new paid step.
    for marker in (
        dest / "STOP",
        *dest.glob("*/.tf-fanout/STOP"),
        *dest.glob("*/.tf-fanout/run-*/emergency-stop.json"),
    ):
        if marker.exists() or marker.is_symlink():
            raise RuntimeError("Benchmark stopped. Inspect the existing run.")


def workers(folder, inputs):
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
    check_stop(folder.parent)
    code = subprocess.run(cmd, cwd=folder, env=env, stdin=subprocess.DEVNULL).returncode
    check_stop(folder.parent)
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


def coordinator(folder, data):
    prompt = GOAL + "\n" + FORMAT + "\n" + json.dumps(data)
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
        "gpt-6.2-sol",
        "-c",
        'model_reasoning_effort="medium"',
        "-",
    ]
    path = folder / "events.jsonl"
    check_stop(folder.parent)
    with path.open("xb") as out:
        subprocess.run(cmd, cwd=folder, input=prompt.encode(), stdout=out, check=True, timeout=180)
    events = [json.loads(s) for s in path.read_bytes().splitlines()]
    (item,) = [e["item"] for e in events if e["type"] == "item.completed"]
    (usage,) = [e["usage"] for e in events if e["type"] == "turn.completed"]
    if item["type"] != "agent_message" or any(
        e["type"] == "item.started" and e["item"]["type"] != "agent_message" for e in events
    ):
        raise ValueError("Unexpected coordinator activity")
    try:
        reply = json.loads(item["text"])
    except ValueError:
        reply = {}
    return reply, usage["input_tokens"], usage["output_tokens"], usage.get("cached_input_tokens")


def score(reply, expected, eligible):
    if not isinstance(reply, dict):
        return 0
    return sum(
        key in eligible and reply.get(key) == truth and type(reply[key]["match"]) is bool
        for key, truth in expected.items()
    )


def main(dest, long=False):
    if dest.is_relative_to(ROOT):
        raise ValueError("Choose a fresh output directory outside the checkout")
    if os.getenv("TF_CHAT_URL") != "https://api.tokenfactory.nebius.com/v1/chat/completions":
        raise ValueError("Source examples/token-factory.sh first")
    if not os.getenv("NEBIUS_API_KEY"):
        raise ValueError("Missing NEBIUS_API_KEY")
    dest.mkdir(mode=0o700)
    cases = list(traces(long))
    inputs = {k: text for k, text, _ in cases}
    expected = {k: truth for k, _, truth in cases}
    with (dest / "pairs.csv").open("x", newline="") as stream:
        csvout = csv.writer(stream, lineterminator="\n")
        csvout.writerow(
            "size,pair,arm,seconds,correct,held,frontier_in,frontier_out,worker_in,worker_out,frontier_cached,worker_cached".split(
                ","
            )
        )
        for n, arm in enumerate(("solo", "fanout", "fanout", "solo", "solo", "fanout")):
            pair = n // 2 + 1
            folder = dest / f"{pair}-{arm}"
            folder.mkdir()
            for key, text in inputs.items():
                (folder / (key + ".txt")).write_text(text)
            start = time.monotonic()
            data, tokens, cached, held = (
                workers(folder, inputs) if arm == "fanout" else (inputs, [0, 0], 0, 0)
            )
            reply, inp, out, hits = coordinator(folder, data)
            elapsed = round(time.monotonic() - start, 3)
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
            csvout.writerow(row)
            stream.flush()
            print(row, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--long", action="store_true", help="Use 600 unrelated rows instead of 60")
    args = parser.parse_args()
    main(args.dest.resolve(), args.long)
