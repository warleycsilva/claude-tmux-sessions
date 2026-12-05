"""Resolve the transcript file for a tmux session."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class LogSource:
    kind: str  # transcript | transcript-by-title | screen
    path: Optional[Path]
    session_id: Optional[str]
    pane_id: Optional[str]


@dataclass
class SubagentRef:
    path: Path
    description: str
    agent_type: Optional[str]


def slug(cwd: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def _last_title(path: Path) -> Optional[str]:
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            f.seek(max(0, size - 256 * 1024))
            data = f.read()
    except OSError:
        return None
    title = None
    for line in data.splitlines():
        if line.startswith(b'{"type":"custom-title"') or b'"custom-title"' in line[:60]:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("type") == "custom-title":
                title = d.get("customTitle")
    return title


def find_by_title(project_dir: Path, titles: set) -> Optional[Path]:
    project_dir = Path(project_dir)
    if not project_dir.is_dir():
        return None
    cands = sorted(project_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in cands:
        t = _last_title(p)
        if t and t in titles:
            return p
    return None


def subagents(transcript: Path) -> dict:
    d = Path(transcript).with_suffix("") / "subagents"
    res = {}
    if not d.is_dir():
        return res
    for meta in d.glob("agent-*.meta.json"):
        try:
            m = json.loads(meta.read_text())
        except (OSError, ValueError):
            continue
        tid = m.get("toolUseId")
        jl = meta.with_name(meta.name.replace(".meta.json", ".jsonl"))
        if tid and jl.exists():
            res[tid] = SubagentRef(jl, str(m.get("description", "")), m.get("agentType"))
    return res


def resolve_source(info, deps) -> LogSource:
    home = Path(deps.claude_home)
    c = info.claude
    pane_id = info.pane.id if info.pane else None
    sid = c.session_id if c else None
    if sid and info.cwd:
        p = home / "projects" / slug(info.cwd) / f"{sid}.jsonl"
        if p.exists():
            return LogSource("transcript", p, sid, pane_id)
    titles = {t for t in ((c.name if c else None), info.name) if t}
    cwds = []
    for cand in (info.cwd, info.pane.cwd if info.pane else None):
        if cand and cand not in cwds:
            cwds.append(cand)
    if info.start_script:
        from ..runinfo import parse_script
        wt = parse_script(Path(info.start_script))[0]
        if wt and wt not in cwds:
            cwds.append(wt)
    for cwd in cwds:
        p = find_by_title(home / "projects" / slug(cwd), titles)
        if p:
            return LogSource("transcript-by-title", p, p.stem, pane_id)
    return LogSource("screen", None, sid, pane_id)
