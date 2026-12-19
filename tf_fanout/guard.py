"""Check emergency conditions before starting a TF process. Never stop active work."""

import ctypes
import os
import resource
import sys
import threading
from contextlib import contextmanager
from pathlib import Path


class EmergencyStop(ValueError):
    pass


_starting = threading.Lock()


def _pids(used, limit, pending):
    # Leave 5% for the host. Allow for a launcher and child per pending job.
    if limit != resource.RLIM_INFINITY and (used + 2 * pending) * 100 >= limit * 95:
        raise EmergencyStop("insufficient process headroom")


def _mac(pending):
    libc = ctypes.CDLL(None, use_errno=True)

    def read(name):
        value = ctypes.c_int()
        size = ctypes.c_size_t(ctypes.sizeof(value))
        if libc.sysctlbyname(name, ctypes.byref(value), ctypes.byref(size), None, 0):
            raise OSError(ctypes.get_errno(), name.decode())
        return value.value

    if read(b"kern.memorystatus_vm_pressure_level") & 4:
        raise EmergencyStop("critical macOS memory pressure")
    # The sizing call includes spare capacity. Count only the returned PID bytes.
    size = libc.proc_listpids(1, 0, None, 0)  # PROC_ALL_PIDS
    if size <= 0:
        raise OSError("process count unavailable")
    buf = ctypes.create_string_buffer(size)
    total = libc.proc_listpids(1, 0, buf, size)
    own = libc.proc_listpids(4, os.getuid(), buf, size)  # PROC_UID_ONLY
    if not 0 < own <= total < size:
        raise OSError("incomplete process count")
    _pids(total // 4, read(b"kern.maxproc"), pending)
    _pids(own // 4, resource.getrlimit(resource.RLIMIT_NPROC)[0], pending)


def _memory(available, total):
    if available < min(total * 0.03, 512 * 1024**2):
        raise EmergencyStop("critical Linux memory pressure")


def _linux(pending, proc=Path("/proc"), groups=Path("/sys/fs/cgroup")):
    info = (proc / "meminfo").read_text().splitlines()
    mem = {row.split()[0]: int(row.split()[1]) * 1024 for row in info}
    _memory(mem["MemAvailable:"], mem["MemTotal:"])
    tasks = int((proc / "loadavg").read_text().split()[3].split("/")[1])
    _pids(tasks, int((proc / "sys/kernel/threads-max").read_text()), pending)

    # A systemd slice may be tighter than the process's own cgroup v2 limits.
    entries = (proc / "self/cgroup").read_text().splitlines()
    relative = next((line[3:].lstrip("/") for line in entries if line.startswith("0::")), "")
    group = groups / relative if ".." not in Path(relative).parts else groups
    while True:
        for name in ("pids", "memory"):
            try:
                maximum = (group / (name + ".max")).read_text().strip()
            except FileNotFoundError:
                continue
            if maximum == "max":
                continue
            current = int((group / (name + ".current")).read_text())
            if name == "pids":
                _pids(current, int(maximum), pending)
            else:
                # Reclaimable file cache alone must not trip the stop.
                stats = dict(line.split() for line in (group / "memory.stat").read_text().splitlines())
                _memory(int(maximum) - current + int(stats.get("inactive_file", 0)), int(maximum))
        if group == groups:
            break
        group = group.parent


def _pressure(pending):
    if sys.platform == "darwin":
        _mac(pending)
    elif sys.platform == "linux":
        _linux(pending)
    else:
        raise EmergencyStop("unsupported host")


def check(root: Path, pending=1):
    if pending < 1:
        raise EmergencyStop("invalid launch count")
    try:
        try:
            (root / ".tf-fanout/STOP").lstat()
        except FileNotFoundError:
            pass
        else:
            raise EmergencyStop("manual stop at .tf-fanout/STOP")
        _pressure(pending)
    except EmergencyStop:
        raise
    except (AttributeError, IndexError, KeyError, OSError, ValueError) as exc:
        raise EmergencyStop(f"cannot check host resources ({exc})") from exc


@contextmanager
def admit(root: Path, on_stop=None):
    # Only serialize the final check and process creation within this runner.
    with _starting:
        try:
            check(root)
            yield
        except EmergencyStop as exc:
            if on_stop:
                on_stop(exc)
            raise
