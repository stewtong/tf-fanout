"""Run a trusted Python check against untrusted files in an OS sandbox."""

import os
import selectors
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

_LIMIT = 65536
_READY = b"tf-fanout: isolated\n"

# Do not interpolate filenames into the profile. Only the Python launcher and
# its framework executable may exec. There is no process-fork or network grant.
_MAC = """
(version 1)
(deny default)
(allow process-exec (literal (param "PY")) (literal (param "APP")))
(allow file-read* file-map-executable
    (literal (param "PY")) (literal (param "APP")) (literal (param "LIB"))
    (subpath (param "STD")) (subpath "/usr/lib") (subpath "/System/Library"))
(deny file-read* file-map-executable (subpath (param "SITE")))
(allow file-read* (literal "/"))
(allow file-read-metadata (path-ancestors (param "PY"))
    (path-ancestors (param "STD")) (path-ancestors (param "SRC")))
(allow file-read* (literal (param "CHECK")) (subpath (param "SRC")))
"""

_START = """
import errno, os, runpy, sys
if sys.version_info < (3, 11):
    raise RuntimeError("unsupported Python")
sys.argv.pop(0)
os.environ.clear()
try:
    open("../private", "rb").close()
except PermissionError:
    pass
else:
    raise RuntimeError("host files are visible")
for path in (sys.argv[0], os.path.basename(os.path.dirname(sys.argv[0]))):
    try:
        open(path, "ab").close()
    except OSError as exc:
        if exc.errno not in (errno.EACCES, errno.EPERM, errno.EROFS):
            raise
    else:
        raise RuntimeError("writable check sandbox")
os.write(1, b"tf-fanout: isolated\\n")
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def interpreter() -> Path:
    if sys.platform == "darwin":
        return Path(sys.executable).resolve()
    raise ValueError("check isolation unavailable on this platform")


def _command(src: Path, check: Path):
    py = interpreter()
    base = Path(sys.base_prefix).resolve()
    std = base / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}"
    paths = {
        "PY": py,
        "APP": base / "Resources/Python.app/Contents/MacOS/Python",
        "LIB": base / "Python",
        "STD": std,
        "SITE": std / "site-packages",
        "SRC": src,
        "CHECK": check,
    }
    if not paths["APP"].is_file() or not paths["LIB"].is_file():
        raise ValueError("check isolation requires a framework Python on macOS")
    args = ["/usr/bin/sandbox-exec", "-p", _MAC]
    for name, path in paths.items():
        args.extend(["-D", f"{name}={path}"])
    return [*args, py, "-I", "-B", "-S", "-c", _START, check]


def _collect(proc, timeout):
    end = time.monotonic() + timeout
    data = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        while selector.select(end - time.monotonic()):
            chunk = os.read(proc.stdout.fileno(), 8192)
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > _LIMIT + len(_READY):
                raise ValueError("check output limit exceeded")
            if time.monotonic() >= end:
                raise ValueError("check timed out")
        else:
            raise ValueError("check timed out")
    try:
        code = proc.wait(timeout=max(0, end - time.monotonic()))
    except subprocess.TimeoutExpired as exc:
        raise ValueError("check timed out") from exc
    if not data.startswith(_READY):
        raise ValueError("check isolation unavailable or setup failed")
    if code < 0:
        raise ValueError("check interrupted by signal")
    output = data[len(_READY) :].decode("utf-8", "replace")
    if len(output.encode()) > _LIMIT:
        raise ValueError("check output limit exceeded")
    return code, output


def run_check(files: dict[str, bytes], script: bytes, timeout: int) -> tuple[int, str]:
    if type(timeout) is not int or not 1 <= timeout <= 120:
        raise ValueError("invalid check timeout")
    try:
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp).resolve()
            src = root / "src"
            src.mkdir()
            (root / "private").touch()  # Read-denial probe outside both grants.
            check = root / "check.py"
            check.write_bytes(script)
            for name, data in files.items():
                path = Path(name)
                if path.is_absolute() or ".." in path.parts:
                    raise ValueError("invalid check input path")
                dest = src / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as handle:
                    handle.write(data)
            with subprocess.Popen(
                _command(src, check),
                cwd=src,
                env={},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            ) as proc:
                try:
                    return _collect(proc, timeout)
                finally:
                    if proc.poll() is None:
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
    except OSError as exc:
        raise ValueError("check isolation unavailable or staging failed") from exc
