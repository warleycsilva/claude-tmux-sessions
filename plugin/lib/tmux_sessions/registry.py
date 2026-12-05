"""Reader for ~/.claude/sessions/<pid>.json (never opens *.key files)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import procs
from .procs import proc_starttime  # noqa: F401  (re-exported)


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
    started_at: Optional[int] = None
    updated_at: Optional[int] = None
    waiting_for: Optional[str] = None


def pane_id_of(target: Optional[str]) -> Optional[str]:
    if not target:
        return None
    m = re.search(r"\.(%\d+)$", target)
    return m.group(1) if m else None


def load_registry(claude_home: Path, proc: Optional[Path] = None) -> list[RegistryEntry]:
    system = procs.backend(proc)
    out: list[RegistryEntry] = []
    sdir = Path(claude_home) / "sessions"
    if not sdir.is_dir():
        return out
    for f in sorted(sdir.glob("*.json")):
        if f.name.endswith(".key"):
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            pid = int(d["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        ps = d.get("procStart")
        if not system.alive(pid) or not system.same_process(pid, ps, d.get("startedAt")):
            continue
        out.append(RegistryEntry(  # socket paths in the file are deliberately not read
            pid=pid,
            session_id=str(d.get("sessionId") or ""),
            cwd=str(d.get("cwd") or ""),
            name=d.get("name"),
            status=d.get("status"),
            status_updated_at=d.get("statusUpdatedAt"),
            proc_start=str(ps) if ps is not None else None,
            tmux_target=d.get("tmux"),
            started_at=d.get("startedAt"),
            updated_at=d.get("updatedAt"),
            waiting_for=d.get("waitingFor") if isinstance(d.get("waitingFor"), str) else None,
        ))
    return out
