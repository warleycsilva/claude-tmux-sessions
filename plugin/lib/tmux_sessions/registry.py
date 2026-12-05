"""Reader for ~/.claude/sessions/<pid>.json (never opens *.key files)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class RegistryEntry:
    pid: int
    session_id: str
    cwd: str
    name: Optional[str]
    status: Optional[str]
    status_updated_at: Optional[int]
    proc_start: Optional[str]
    tmux_target: Optional[str]


def pane_id_of(target: Optional[str]) -> Optional[str]:
    if not target:
        return None
    m = re.search(r"\.(%\d+)$", target)
    return m.group(1) if m else None


def proc_starttime(pid: int, proc: Path) -> Optional[str]:
    try:
        raw = (proc / str(pid) / "stat").read_text()
    except OSError:
        return None
    rest = raw[raw.rfind(")") + 2:].split()
    # field 22 overall; rest begins at field 3 -> index 19
    return rest[19] if len(rest) > 19 else None


def load_registry(claude_home: Path, proc: Path) -> list[RegistryEntry]:
    out: list[RegistryEntry] = []
    sdir = Path(claude_home) / "sessions"
    if not sdir.is_dir():
        return out
    for f in sorted(sdir.glob("*.json")):
        if f.name.endswith(".key"):
            continue
        try:
            d = json.loads(f.read_text())
            pid = int(d["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not (Path(proc) / str(pid)).exists():
            continue
        ps = d.get("procStart")
        if ps is not None:
            if proc_starttime(pid, Path(proc)) != str(ps):
                continue
        out.append(RegistryEntry(
            pid=pid,
            session_id=str(d.get("sessionId") or ""),
            cwd=str(d.get("cwd") or ""),
            name=d.get("name"),
            status=d.get("status"),
            status_updated_at=d.get("statusUpdatedAt"),
            proc_start=str(ps) if ps is not None else None,
            tmux_target=d.get("tmux"),
        ))
    return out
