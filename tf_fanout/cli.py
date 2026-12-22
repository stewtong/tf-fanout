"""Run one batch, preserving preflight and per-job decisions."""

import argparse
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from . import chat, config, guard, proposal, worker
from .jobs import prepare
from .usage import Export

PROBE = "Stay on this host. No tools, network, SSH, delegation or writes. Reply only READY."


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def select(root, run, routes, seconds, stop, export=None):
    deadline = time.monotonic() + seconds
    attempts = []
    for i, route in enumerate(routes):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        path = run / f"probe-{i}.txt"
        start = time.monotonic()
        result = worker.launch(root, route, path, PROBE, stop, timeout=remaining / (len(routes) - i))
        if result.reason == "ok":
            raw = path.read_bytes()
            if raw.strip() != b"READY" or sha256(raw).hexdigest() != result.digest:
                result = worker.Result("invalid_probe", result.session, usage=result.usage)
        if time.monotonic() > deadline:
            result = worker.Result("budget_exhausted", result.session, usage=result.usage)
        attempts.append({"route": route.name, "reason": result.reason, "session": result.session})
        chosen = result.reason == "ok"
        if export:
            export.record(route, "READY" if chosen else "FAILED", result.reason, result.usage, start)
        save(run / "readiness.json", {"attempts": attempts, "route": route.name if chosen else None})
        print("probe", route.name, result.reason, flush=True)
        if chosen:
            return route
        if not result.fallback:
            break
    raise ValueError("no verified route, no jobs dispatched")


def dispatch(root, run, jobs, route, limit, goal, context, stop, job_timeout=None, export=None):
    def execute(item):
        index, job = item
        result = None
        log = {
            "job": job.name,
            "route": route.name,
            "model": route.model,
            "sources": {
                k: {"path": str(s.path.relative_to(root)), "sha256": s.digest} for k, s in job.sources.items()
            },
            "status": "HOLD",
        }
        out = run / f"{job.name}.answer.txt"
        start = time.monotonic()
        log["start"] = time.time()
        try:
            prompt = job.prompt(goal, context)
            log["prompt_sha256"] = sha256(prompt.encode()).hexdigest()
            result = worker.launch(root, route, out, prompt, stop, job=job, timeout=job_timeout)
            log.update(reason=result.reason, session=result.session)
            raw = b""
            if out.is_file():
                raw = out.read_bytes()
                log["answer_sha256"] = sha256(raw).hexdigest()
            if not all(s.unchanged() for s in job.sources.values()):
                log["reason"] = "source_changed"
                stop.set()
            elif result.reason == "ok":
                if log.get("answer_sha256") != result.digest or not raw:
                    log["reason"] = "invalid_evidence"
                elif reason := job.evidence_error(raw.decode()):
                    log["reason"] = reason
                elif job.editable:
                    try:
                        meta, patch, _ = proposal.materialize(root, job, raw)
                    except ValueError:
                        log["reason"] = "invalid_patch"
                    else:
                        (run / f"{job.name}.patch").write_bytes(patch)
                        log.update(proposal=meta, status="REVIEW")
                else:
                    log["status"] = "REVIEW"
        except guard.EmergencyStop as exc:
            stop.set()
            log.update(reason=str(exc), status="NOT_STARTED")
        except Exception as exc:
            stop.set()
            log["reason"] = type(exc).__name__
        log["seconds"] = round(time.monotonic() - start, 4)
        if export:
            export.record(
                route,
                log["status"],
                log["reason"],
                result.usage if result else None,
                start,
                index,
                start - queued,
            )
        save(run / f"{job.name}.checks.json", log)
        print(log["status"], job.name, log["reason"], flush=True)
        return log

    guard.check(root, pending=limit)
    queued = time.monotonic()
    with ThreadPoolExecutor(max_workers=limit) as pool:
        try:
            results = list(pool.map(execute, enumerate(jobs, 1)))
        except BaseException:
            stop.set()
            raise
    return results


def target(route, preview):
    info = {"backend": route.backend, "model": route.model}
    info["tool_policy"] = "no_local_tools" if route.backend == "chat" else "codex_restrictions_and_audit"
    if route.backend == "chat":
        missing = [name for name in (route.url_env, route.key_env) if not os.environ.get(name)]
        info.update(url_env=route.url_env, key_env=route.key_env, missing=missing)
        if missing and not preview:
            raise ValueError(f"route {route.name}: set {' and '.join(missing)} in the environment")
        if route.url_env not in missing:
            url = chat.endpoint(os.environ[route.url_env])
            if url is None:
                raise ValueError(f"route {route.name}: invalid HTTPS endpoint in {route.url_env}")
            info["host"], info["port"], _ = url
    else:
        info["launcher_found"] = shutil.which(route.backend) is not None
        if not preview and not info["launcher_found"]:
            raise ValueError(f"route {route.name}: command {route.backend} not found on PATH")
    return info


def batch(args):
    root = Path.cwd().resolve()
    cfg = config.load(args.config)
    routes = cfg.choices(args.prefer, args.route)
    if not args.goal.strip():
        raise ValueError("provide a nonempty goal")
    jobs = prepare(root, args.job)
    if getattr(args, "edit", None):
        jobs = proposal.assign(root, jobs, args.edit)
    requested = args.parallelism if args.parallelism is not None else cfg.parallelism
    limit = len(jobs) if requested == "all" else min(len(jobs), requested)
    plan = {
        "routes": [r.name for r in routes],
        "parallelism": limit,
        "jobs": [j.name for j in jobs],
        "job_timeout": args.job_timeout,
        "inputs": {
            j.name: [
                {"path": str(s.path.relative_to(root)), "bytes": len(s.text.encode("utf-8"))}
                for s in j.sources.values()
            ]
            for j in jobs
        },
        "targets": {r.name: target(r, args.dry_run) for r in routes},
    }
    if jobs[0].editable:
        plan["edits"] = {j.name: str(j.sources[j.editable].path.relative_to(root)) for j in jobs}
    if args.dry_run:
        print(json.dumps(plan, indent=2))
        return 0

    parent = root / ".tf-fanout"
    if parent.is_symlink():
        raise ValueError("refusing symlinked output directory")
    parent.mkdir(mode=0o700, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run-", dir=parent))
    (run / ".gitignore").write_text("*\n", encoding="ascii")
    print("run", run, flush=True)
    save(run / "plan.json", plan)
    stop = threading.Event()
    export = Export() if args.export_usage else None
    exit_code = None
    try:
        guard.check(root, pending=limit)
        route = select(root, run, routes, cfg.probe_seconds, stop, export)
        results = dispatch(
            root, run, jobs, route, limit, args.goal, args.context, stop, args.job_timeout, export
        )
        save(run / "summary.json", {"route": route.name, "parallelism": limit, "results": results})
        exit_code = 0 if all(row["status"] == "REVIEW" for row in results) else 1
        return exit_code
    except (guard.EmergencyStop, RuntimeError, KeyboardInterrupt):
        stop.set()
        raise
    finally:
        if stop.is_set():
            save(run / "emergency-stop.json", {"stopped": True, "jobs": plan["jobs"]})
        if export:
            try:
                export.write(run, len(jobs), limit, exit_code is not None)
            except OSError as exc:
                message = "usage export failed. Inspect the run before retrying"
                if exit_code == 0:
                    raise ValueError(message) from exc
                # Preserve a prior failure or interrupt.
                print("tf-fanout:", message, file=sys.stderr)


def parallelism(value):
    if value == "all":
        return value
    if not value.isascii() or not value.isdecimal() or int(value) < 1:
        raise argparse.ArgumentTypeError("use a positive integer or all")
    return int(value)


def parse(argv):
    mode = argv[0] if argv and argv[0] in ("propose", "execute") else None
    p = argparse.ArgumentParser(
        prog="tf-fanout" + (" " + mode if mode else ""),
        description=__doc__,
        epilog="See also tf-fanout propose --help and tf-fanout execute --help." if not mode else None,
        allow_abbrev=False,
    )
    if mode == "execute":
        from .checks import run

        p.add_argument("--manifest", required=True, type=Path, help="trusted external TOML file")
        p.add_argument("--check", required=True, help="named isolated Python check")
        p.add_argument("--proposal", type=Path, help="reviewed NAME.checks.json in a local run directory")
        p.add_argument("files", nargs="+", help="snapshot inputs in original job order")
        return run(p.parse_args(argv[1:]))
    if mode == "propose":
        p.add_argument("--edit", action="append", required=True, help="one editable input per job")
    p.add_argument("--config", type=Path, default=Path("tf-fanout.toml"))
    p.add_argument("--goal", required=True)
    p.add_argument("--context", default="")
    p.add_argument(
        "--job",
        action="append",
        nargs="+",
        required=True,
        metavar="NAME_OR_PATH",
        help="NAME FILE [FILE ...], repeat for each assignment",
    )
    p.add_argument("-j", "--parallelism", type=parallelism, help="maximum active workers or all")
    p.add_argument(
        "--job-timeout",
        type=float,
        metavar="SECONDS",
        help="limit each worker after launch to at most 2147483 seconds (default: no time limit)",
    )
    choice = p.add_mutually_exclusive_group()
    choice.add_argument("--prefer", help="start here and allow later routes")
    choice.add_argument("--route", help="use this route exclusively")
    p.add_argument("--dry-run", action="store_true", help="validate inputs and print plan offline")
    p.add_argument(
        "--export-usage", action="store_true", help="write local usage.jsonl with model and route labels"
    )
    args = p.parse_args(argv[1:] if mode else argv)
    # poll() accepts a signed 32-bit timeout in milliseconds.
    if args.job_timeout is not None and not 0 < args.job_timeout <= 2_147_483:
        p.error("--job-timeout requires a positive number of seconds up to 2147483")
    return batch(args)


def main(argv=None):
    try:
        return parse(sys.argv[1:] if argv is None else argv)
    except (ValueError, OSError, RuntimeError) as exc:
        # Malformed config and input errors can include sensitive values.
        message = str(exc) if type(exc) in (ValueError, guard.EmergencyStop) else type(exc).__name__
        print("tf-fanout:", message, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
