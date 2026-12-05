"""/proc helpers: tokenized cmdline (never printed), RC detection, descendants."""
from __future__ import annotations

import os
import subprocess
from collections import deque
from pathlib import Path
from typing import Optional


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


def etime_seconds(pid: int) -> Optional[int]:
    try:
        r = subprocess.run(["ps", "-o", "etimes=", "-p", str(pid)], capture_output=True, text=True, timeout=3)
        return int(r.stdout.strip())
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return None


def _ppid(pid: int, proc: Path) -> Optional[int]:
    try:
        raw = (Path(proc) / str(pid) / "stat").read_text()
    except OSError:
        return None
    rest = raw[raw.rfind(")") + 2:].split()
    return int(rest[1]) if len(rest) > 1 else None


def find_claude_descendant(root_pid: int, proc: Path) -> Optional[int]:
    proc = Path(proc)
    children: dict[int, list[int]] = {}
    for d in proc.iterdir():
        if not d.name.isdigit():
            continue
        pp = _ppid(int(d.name), proc)
        if pp is not None:
            children.setdefault(pp, []).append(int(d.name))
    q = deque([root_pid])
    seen = set()
    while q:
        p = q.popleft()
        if p in seen:
            continue
        seen.add(p)
        argv = cmdline(p, proc)
        if argv and os.path.basename(argv[0]) == "claude":
            return p
        q.extend(children.get(p, []))
    return None
