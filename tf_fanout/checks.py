"""Rebuild a snapshot from explicit inputs, then run one trusted external check."""

import json
import os
import stat
import time
import tomllib
from hashlib import sha256
from pathlib import Path

from . import guard, proposal, sandbox
from .config import NAME
from .jobs import MAX_BYTES, prepare, unique_fields


def read(path, limit):
    info = path.lstat()
    if path.resolve() != path or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        raise ValueError("expected a bounded regular file without links")
    return path.read_bytes()


def trusted(root, manifest, name):
    path = Path(os.path.abspath(manifest))
    project = next((p for p in (root, *root.parents) if (p / ".git").exists()), root)
    if not NAME.fullmatch(name) or any(p.samefile(project) for p in path.parents):
        raise ValueError("choose a named check from a manifest outside the project")
    spec = tomllib.loads(read(path, MAX_BYTES).decode())
    entries = spec.get("checks")
    item = entries.get(name) if isinstance(entries, dict) else None
    if not isinstance(item, dict) or set(item) != {"script", "timeout", "python"}:
        raise ValueError("check requires script, timeout and python")
    filename, timeout = item["script"], item["timeout"]
    if (
        not isinstance(filename, str)
        or not filename.endswith(".py")
        or not NAME.fullmatch(filename[:-3])
        or type(timeout) is not int
        or not 1 <= timeout <= 120
    ):
        raise ValueError("expected a sibling Python check and a 1 to 120 second timeout")
    if item["python"] != str(sandbox.interpreter()):
        raise ValueError("manifest must pin the resolved check interpreter")
    script = read(path.with_name(filename), MAX_BYTES)
    if not script.strip():
        raise ValueError("empty check")
    return script, timeout, item["python"]


def rebuild(root, job, receipt):
    path = receipt.absolute()
    name = path.name.removesuffix(".checks.json")
    if (
        path.parent.parent != root / ".tf-fanout"
        or not path.parent.name.startswith("run-")
        or not NAME.fullmatch(name)
        or path.name != name + ".checks.json"
    ):
        raise ValueError("expected .tf-fanout/run-*/NAME.checks.json")
    try:
        log = json.loads(read(path, MAX_BYTES), object_pairs_hook=unique_fields)
        answer = read(path.with_name(name + ".answer.txt"), 2_000_000)
        patch = read(path.with_name(name + ".patch"), MAX_BYTES)
        names = proposal.paths(root, job)
        sources = {k: {"path": names[k], "sha256": s.digest} for k, s in job.sources.items()}
        if (
            log["job"] != name
            or log["status"] != "REVIEW"
            or log["reason"] != "ok"
            or log["sources"] != sources
            or log["answer_sha256"] != sha256(answer).hexdigest()
        ):
            raise ValueError
        (job,) = proposal.assign(root, [job], [log["proposal"]["target"]])
        if not job.validate(answer.decode()):
            raise ValueError
        meta, expected, updated = proposal.materialize(root, job, answer)
        if patch != expected or log["proposal"] != meta:
            raise ValueError
        return meta, updated
    except (KeyError, TypeError, RecursionError, ValueError) as exc:
        raise ValueError("invalid proposal or changed inputs") from exc


def run(args):
    root = Path.cwd().resolve()
    script, timeout, python = trusted(root, args.manifest, args.check)
    (job,) = prepare(root, [["snapshot", *args.files]])
    names = proposal.paths(root, job)
    files = {names[k]: s.text.encode() for k, s in job.sources.items()}
    meta = None
    if args.proposal:
        meta, updated = rebuild(root, job, args.proposal)
        files[meta["target"]] = updated
    hashes = {name: sha256(data).hexdigest() for name, data in files.items()}
    guard.check(root)
    start = time.monotonic()
    code, output = sandbox.run_check(files, script, timeout)
    elapsed = time.monotonic() - start
    if not all(s.unchanged() for s in job.sources.values()) or (
        meta and rebuild(root, job, args.proposal)[0] != meta
    ):
        raise ValueError("inputs changed during check")
    receipt = {
        "status": "PASSED" if code == 0 else "FAILED",
        "check": args.check,
        "argv": [python, "-I", "-B", "-S", "-c", "<bootstrap>", "<snapshot>/check.py"],
        "bootstrap_sha256": sha256(sandbox._START.encode()).hexdigest(),
        "script_sha256": sha256(script).hexdigest(),
        "timeout": timeout,
        "seconds": round(elapsed, 4),
        "exit": code,
        "output": output,
        "files": hashes,
        "tree_sha256": sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest(),
        "proposal": meta,
        "changed": [meta["target"]] if meta else [],
    }
    print(json.dumps(receipt))
    return int(code != 0)
