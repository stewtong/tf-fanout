"""Write an optional, local v1 usage stream. Never serialize a plan or a check."""

import json
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path


class Export:
    def __init__(self):
        self.start = time.monotonic()
        self.rows = []
        self.lock = threading.Lock()

    def record(self, route, status, reason, usage, start, job=None, queue=0):
        # Only fixed launcher codes, never exceptions or provider messages.
        if not re.fullmatch(r"[a-z_]+|http_[45][0-9]{2}", reason):
            reason = "stopped" if status == "NOT_STARTED" else "error"
        row = dict(
            role="probe" if job is None else "worker",
            job=job,
            route=route.name,
            model=route.model if "://" not in route.model else "redacted",
            backend=route.backend,
            status=status,
            reason=reason,
            queue_ms=round(queue * 1000),
            elapsed_ms=round((time.monotonic() - start) * 1000),
        )
        for key in ("input", "cached", "output", "writes"):
            row[key] = (usage or {}).get(key)
        with self.lock:
            self.rows.append(row)

    def write(self, run, jobs, limit, complete):
        header = dict(
            version=1,
            batch=uuid.uuid4().hex,
            jobs=jobs,
            parallelism=limit,
            attempts=len(self.rows),
            complete=complete,
            wall_ms=round((time.monotonic() - self.start) * 1000),
        )
        with tempfile.NamedTemporaryFile(mode="w", dir=run, delete=False, encoding="utf-8") as stream:
            print(json.dumps(header), file=stream)
            for index, row in enumerate(sorted(self.rows, key=lambda r: r["job"] or 0), 1):
                print(json.dumps(dict(row, attempt=index)), file=stream)
        Path(stream.name).replace(run / "usage.jsonl")
