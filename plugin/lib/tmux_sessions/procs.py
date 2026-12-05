"""Process inspection. Command lines are tokenized to find Claude and never printed.

Backends, in order: psutil when installed, a /proc filesystem, or a basic fallback that uses
only the standard library (and `ps` on POSIX). An explicit TMUX_SESSIONS_PROC location wins."""
from __future__ import annotations

import os
import subprocess
import time
from collections import deque
from pathlib import Path
from typing import Optional

try:  # optional, never required
    import psutil
except ImportError:  # pragma: no cover - exercised by hiding psutil in tests
    psutil = None

DEFAULT_PROC = Path("/proc")
IS_WINDOWS = os.name == "nt"
START_SLACK = 10  # seconds of tolerance between process creation and the registry start time


def proc_starttime(pid: int, proc: Path) -> Optional[str]:
    try:
        raw = (Path(proc) / str(pid) / "stat").read_text()
    except OSError:
        return None
    rest = raw[raw.rfind(")") + 2:].split()
    # field 22 overall; rest begins at field 3 -> index 19
    return rest[19] if len(rest) > 19 else None


def cmdline(pid: int, proc: Path) -> list[str]:
    try:
        raw = (Path(proc) / str(pid) / "cmdline").read_bytes()
    except OSError:
        return []
    return [t.decode("utf-8", "replace") for t in raw.split(b"\0") if t != b""]


def has_remote_control(argv: list[str]) -> bool:
    for tok in argv:
        if tok == "--":
            break
        if tok == "--remote-control" or tok.startswith("--remote-control="):
            return True
    return False


def is_claude(executable: str) -> bool:
    name = executable.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name in ("claude", "claude.exe")


def parse_etime(text: str) -> Optional[int]:
    """Parse the POSIX `ps -o etime=` format: [[dd-]hh:]mm:ss."""
    s = text.strip()
    try:
        days = 0
        if "-" in s:
            d, s = s.split("-", 1)
            days = int(d)
        parts = [int(p) for p in s.split(":")]
    except ValueError:
        return None
    if not 2 <= len(parts) <= 3:
        return None
    total = 0
    for p in parts:
        total = total * 60 + p
    return days * 86400 + total


def _ps(args: list[str]) -> Optional[str]:
    try:
        r = subprocess.run(["ps", *args], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def etime_seconds(pid: int) -> Optional[int]:
    out = _ps(["-o", "etime=", "-p", str(pid)])
    return parse_etime(out) if out else None


def _ppid(pid: int, proc: Path) -> Optional[int]:
    try:
        raw = (Path(proc) / str(pid) / "stat").read_text()
    except OSError:
        return None
    rest = raw[raw.rfind(")") + 2:].split()
    return int(rest[1]) if len(rest) > 1 else None


def _walk(root: int, children: dict, found) -> Optional[int]:
    q = deque([root])
    seen = set()
    while q:
        p = q.popleft()
        if p in seen:
            continue
        seen.add(p)
        if found(p):
            return p
        q.extend(children.get(p, []))
    return None


def find_claude_descendant(root_pid: int, proc: Path) -> Optional[int]:
    proc = Path(proc)
    children: dict[int, list[int]] = {}
    try:
        entries = list(proc.iterdir())
    except OSError:
        return None
    for d in entries:
        if not d.name.isdigit():
            continue
        pp = _ppid(int(d.name), proc)
        if pp is not None:
            children.setdefault(pp, []).append(int(d.name))

    def found(p):
        argv = cmdline(p, proc)
        return bool(argv) and is_claude(argv[0])

    return _walk(root_pid, children, found)


def _started_before(created: Optional[float], started_ms) -> bool:
    """False when the process was created after the session began, which means the pid was reused."""
    if created is None or not isinstance(started_ms, (int, float)):
        return True
    return created <= started_ms / 1000 + START_SLACK


class FsProc:
    """A /proc style filesystem."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def alive(self, pid: int) -> bool:
        return (self.root / str(pid)).exists()

    def same_process(self, pid: int, proc_start, started_ms) -> bool:
        return proc_start is None or proc_starttime(pid, self.root) == str(proc_start)

    def cmdline(self, pid: int) -> Optional[list]:
        return cmdline(pid, self.root)

    def find_claude(self, root_pid: int) -> Optional[int]:
        return find_claude_descendant(root_pid, self.root)

    def etime(self, pid: int) -> Optional[int]:
        return etime_seconds(pid)


class PsutilProc:
    def __init__(self, lib):
        self.lib = lib

    def alive(self, pid: int) -> bool:
        try:
            return pid > 0 and self.lib.pid_exists(pid)
        except (self.lib.Error, OSError, OverflowError):
            return False

    def _created(self, pid: int) -> Optional[float]:
        try:
            return self.lib.Process(pid).create_time()
        except (self.lib.Error, OSError):
            return None

    def same_process(self, pid: int, proc_start, started_ms) -> bool:
        # On Linux the registry value is the kernel start tick, which allows an exact comparison.
        if proc_start is not None:
            ticks = proc_starttime(pid, DEFAULT_PROC)
            if ticks is not None:
                return ticks == str(proc_start)
        return _started_before(self._created(pid), started_ms)

    def cmdline(self, pid: int) -> Optional[list]:
        try:
            return list(self.lib.Process(pid).cmdline())
        except (self.lib.Error, OSError):
            return None

    def find_claude(self, root_pid: int) -> Optional[int]:
        try:
            root = self.lib.Process(root_pid)
            family = [root, *root.children(recursive=True)]
        except (self.lib.Error, OSError):
            return None
        for p in family:
            argv = self.cmdline(p.pid)
            if argv and is_claude(argv[0]):
                return p.pid
        return None

    def etime(self, pid: int) -> Optional[int]:
        created = self._created(pid)
        return max(0, int(time.time() - created)) if created is not None else None


def _windows_process(pid: int) -> tuple[bool, Optional[float]]:
    """(alive, creation time) through the Win32 API. os.kill must not be used to probe on Windows."""
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 5, None  # access denied: it exists
    try:
        code = wintypes.DWORD()
        if k32.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:  # STILL_ACTIVE
            return False, None
        times = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            return True, None
        ticks = (times[0].dwHighDateTime << 32) + times[0].dwLowDateTime
        return True, ticks / 10_000_000 - 11_644_473_600
    finally:
        k32.CloseHandle(handle)


class BasicProc:
    """No psutil and no /proc. Command lines are not available, so Remote Control is unknown."""

    def alive(self, pid: int) -> bool:
        if pid <= 0:
            return False
        if IS_WINDOWS:
            try:
                return _windows_process(pid)[0]
            except (OSError, AttributeError, OverflowError):
                return False
        try:
            os.kill(pid, 0)  # signal 0: existence check only, nothing is delivered
        except PermissionError:
            return True
        except (OSError, OverflowError):
            return False
        return True

    def _created(self, pid: int) -> Optional[float]:
        if IS_WINDOWS:
            try:
                return _windows_process(pid)[1]
            except (OSError, AttributeError, OverflowError):
                return None
        age = etime_seconds(pid)
        return time.time() - age if age is not None else None

    def same_process(self, pid: int, proc_start, started_ms) -> bool:
        return _started_before(self._created(pid), started_ms)

    def cmdline(self, pid: int) -> Optional[list]:
        return None

    def find_claude(self, root_pid: int) -> Optional[int]:
        out = None if IS_WINDOWS else _ps(["-A", "-o", "pid=,ppid=,comm="])
        if not out:
            return None
        children: dict[int, list[int]] = {}
        names: dict[int, str] = {}
        for line in out.splitlines():
            f = line.split(None, 2)
            if len(f) == 3 and f[0].isdigit() and f[1].isdigit():
                children.setdefault(int(f[1]), []).append(int(f[0]))
                names[int(f[0])] = f[2].strip()
        return _walk(root_pid, children, lambda p: is_claude(names.get(p, "")))

    def etime(self, pid: int) -> Optional[int]:
        created = self._created(pid)
        return max(0, int(time.time() - created)) if created is not None else None


def backend(proc=None):
    """Pick the process backend for a configured /proc location."""
    root = Path(proc) if proc is not None else DEFAULT_PROC
    if root != DEFAULT_PROC:
        return FsProc(root)
    if psutil is not None:
        return PsutilProc(psutil)
    if not IS_WINDOWS and (root / "self").exists():
        return FsProc(root)
    return BasicProc()
