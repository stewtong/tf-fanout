"""Compare pinned CLI worker limits on identical, independently scored ledgers."""

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COUNT = 24
GOAL = (
    "Sum the amounts of the two POSTED entries. Ignore VOID and PENDING entries. "
    "Return the total in answer as a decimal integer string with no other text. "
    "In evidence include exactly two objects, each quoting one complete POSTED "
    "row verbatim from S1 without its newline."
)


def ledgers():
    for i in range(1, COUNT + 1):
        a, b = 127 + 9 * i, 208 + 13 * i
        posted = [f"L{i:02}-B POSTED {a}", f"L{i:02}-D POSTED {b}"]
        rows = [f"L{i:02}-A VOID {500 + i}", posted[0], f"L{i:02}-C PENDING {400 - i}", posted[1]]
        yield f"ledger{i:02}", "\n".join(rows) + "\n", str(a + b), posted


def correct(raw, total, posted):
    try:
        obj = json.loads(raw)
        quotes = [{"source": "S1", "quote": row} for row in posted]
        return obj == {"answer": total, "evidence": quotes} or obj == {
            "answer": total,
            "evidence": quotes[::-1],
        }
    except (ValueError, RecursionError):
        return False


def score(run, job, total, posted, start, no_dispatch):
    path = run / f"{job}.checks.json"
    if not path.exists():
        return "", "", "UNSENT" if no_dispatch else "UNKNOWN", 0
    check = json.loads(path.read_bytes())
    status = check["status"]
    if status == "NOT_STARTED":
        return "", "", "UNSENT", 0
    if status == "REVIEW":
        if not correct((run / f"{job}.answer.txt").read_bytes(), total, posted):
            status = "INVALID"
    elif status == "HOLD" and check["reason"] in {"invalid_evidence", "invalid_response"}:
        status = "INVALID"
    return round(check["start"] - start, 4), check["seconds"], status, int(status == "REVIEW")


def batch(args, number, width, jobs, batches):
    folder = args.output / f"r{number:02}-w{width:02}"
    folder.mkdir()
    command = [
        sys.executable,
        "-B",
        "-m",
        "tf_fanout",
        "--config",
        str(args.config),
        "--route",
        args.route,
        "--goal",
        GOAL,
        "-j",
        str(width),
    ]
    for name, text, _, _ in ledgers():
        filename = name + ".txt"
        (folder / filename).write_text(text, encoding="ascii")
        command.extend(["--job", name, filename])

    print(f"round={number} width={width} starting", flush=True)
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONSAFEPATH="1")
    start = time.time()
    before = time.monotonic()
    code = subprocess.run(
        command,
        cwd=folder,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ).returncode
    wall = round(time.monotonic() - before, 4)

    parent = folder / ".tf-fanout"
    run = next(parent.glob("run-*"), parent)
    readiness = run / "readiness.json"
    ready = readiness.exists() and json.loads(readiness.read_bytes())["route"] == args.route
    if (run / "emergency-stop.json").exists() or (parent / "STOP").is_symlink() or (parent / "STOP").exists():
        state = "EMERGENCY_STOP"
    elif not ready:
        state = "READINESS_FAILED" if readiness.exists() else "ERROR"
    elif code not in (0, 1) or not (run / "summary.json").exists():
        state = "ERROR"
    else:
        state = "COMPLETE"

    count = 0
    for name, _, total, posted in ledgers():
        row = score(run, name, total, posted, start, not ready and code == 2)
        jobs.writerow([number, width, name, *row])
        count += row[-1]
        if row[2] in {"UNKNOWN", "UNSENT"} and state == "COMPLETE":
            state = "ERROR"
    batches.writerow([number, width, wall, code, state, count])
    print(f"round={number} width={width} {state} wall={wall}s correct={count}/{COUNT}", flush=True)
    return state, count


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--route", required=True)
    parser.add_argument("--output", type=Path, required=True, help="new directory outside this checkout")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--widths", type=int, nargs="+", default=[4, 8, 12, 16, 24])
    args = parser.parse_args()
    widths = args.widths
    if args.rounds < 1 or min(widths) < 1 or max(widths) > COUNT or len(widths) != len(set(widths)):
        parser.error("use positive rounds and distinct widths from 1 to 24")
    args.config = args.config.resolve()
    args.output = args.output.resolve()
    if not args.route or not args.config.is_file():
        parser.error("provide an existing configuration and a route name")
    if args.output.is_relative_to(ROOT) or args.output.exists():
        parser.error("choose a new output directory outside this checkout")
    args.output.mkdir(mode=0o700, parents=True)
    failed = False
    with (
        (args.output / "jobs.csv").open("x", newline="") as jf,
        (args.output / "batches.csv").open("x", newline="") as bf,
    ):
        jobs, batches = csv.writer(jf), csv.writer(bf)
        jobs.writerow(["round", "width", "job", "start_offset_s", "seconds", "status", "correct"])
        batches.writerow(["round", "width", "wall_seconds", "exit_code", "status", "correct"])
        for i in range(args.rounds):
            shift = i % len(widths)
            for width in widths[shift:] + widths[:shift]:
                state, count = batch(args, i + 1, width, jobs, batches)
                jf.flush()
                bf.flush()
                if state != "COMPLETE":
                    return 2
                failed |= count != COUNT
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
