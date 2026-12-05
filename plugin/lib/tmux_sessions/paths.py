"""Path helpers that work for POSIX and Windows paths found inside records."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional


def slug(cwd: str) -> str:
    """Project folder name used under ~/.claude/projects for a working directory."""
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def basename(path: str) -> str:
    """Last component of a path, whichever separator it uses."""
    parts = [p for p in re.split(r"[\\/]+", str(path or "")) if p]
    return parts[-1] if parts else ""


def find_transcript(claude_home, session_id: str, cwd: str = "") -> Optional[Path]:
    """Transcript of a session: by the recorded cwd first, then by session id in any project folder.

    The project folder name is never decoded back into a path, because the encoding loses information."""
    if not session_id or basename(session_id) != session_id or any(c in session_id for c in "*?["):
        return None
    projects = Path(claude_home) / "projects"
    if cwd:
        p = projects / slug(cwd) / f"{session_id}.jsonl"
        if p.is_file():
            return p
    try:
        found = sorted(projects.glob(f"*/{session_id}.jsonl"))
    except OSError:
        return None
    return next((p for p in found if p.is_file()), None)
