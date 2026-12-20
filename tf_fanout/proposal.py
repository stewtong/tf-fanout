"""Validate one source-ID diff against immutable inputs. Never apply it to disk."""

import json
import re
from dataclasses import replace
from hashlib import sha256

from .jobs import MAX_BYTES, MAX_PATCH_BYTES

HUNK = re.compile(r"@@ -([0-9]{1,6})(?:,([0-9]{1,6}))? \+([0-9]{1,6})(?:,([0-9]{1,6}))? @@")


def paths(root, job):
    names = {}
    for key, source in job.sources.items():
        name = str(source.path.relative_to(root))
        if source.path.lstat().st_nlink != 1 or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_./-]*", name):
            raise ValueError("use simple relative filenames without links")
        names[key] = name
    return names


def assign(root, jobs, edits):
    remaining = set(edits)
    if len(remaining) != len(edits):
        raise ValueError("duplicate edit target")
    result = []
    for job in jobs:
        selected = [k for k, name in paths(root, job).items() if name in remaining]
        if len(selected) != 1:
            raise ValueError("provide one --edit input per job")
        key = selected[0]
        source = job.sources[key]
        if "\r" in source.text or not source.text.endswith("\n"):
            raise ValueError("edit targets require LF lines with a final newline")
        remaining.remove(str(source.path.relative_to(root)))
        result.append(replace(job, editable=key))
    if remaining:
        raise ValueError("unknown edit target")
    return result


def apply_diff(text, diff, key):
    header = f"--- {key}\n+++ {key}\n"
    if (
        not diff.startswith(header)
        or not diff.endswith("\n")
        or len(diff.encode()) > MAX_PATCH_BYTES
        or "\r" in diff
        or "\0" in diff
    ):
        raise ValueError("invalid patch format")
    original = text.split("\n")[:-1]
    result = []
    cursor = 0
    lines = diff[len(header) :].split("\n")[:-1]
    i = 0
    while i < len(lines):
        match = HUNK.fullmatch(lines[i])
        if not match:
            raise ValueError("expected a unified diff hunk")
        start, old, dest, new = (int(n or 1) for n in match.groups())
        start -= int(old > 0)
        dest -= int(new > 0)
        if not cursor <= start <= len(original) or dest != len(result) + start - cursor:
            raise ValueError("invalid hunk position")
        result.extend(original[cursor:start])
        cursor = start
        i += 1
        changed = False
        while i < len(lines) and not lines[i].startswith("@@"):
            op, body = lines[i][:1], lines[i][1:]
            if op not in (" ", "-", "+"):
                raise ValueError("invalid hunk line")
            if op != "+":
                if cursor >= len(original) or original[cursor] != body:
                    raise ValueError("patch does not match source")
                cursor += 1
            if op != "-":
                result.append(body)
            changed |= op != " "
            i += 1
        if not changed or cursor != start + old or len(result) != dest + new:
            raise ValueError("invalid hunk counts")
    result.extend(original[cursor:])
    updated = "".join(line + "\n" for line in result).encode()
    if not updated.strip() or updated == text.encode() or len(updated) > MAX_BYTES:
        raise ValueError("expected a bounded change to an existing file")
    return updated, diff[len(header) :]


def materialize(root, job, raw):
    if len(raw) > 2_000_000:
        raise ValueError("proposal response too large")
    key = job.editable
    name = paths(root, job)[key]
    updated, hunks = apply_diff(job.sources[key].text, json.loads(raw)["patch"], key)
    patch = f"--- a/{name}\n+++ b/{name}\n{hunks}".encode()
    metadata = {
        "target": name,
        "patch_sha256": sha256(patch).hexdigest(),
        "result_sha256": sha256(updated).hexdigest(),
    }
    return metadata, patch, updated
