"""Run directory resolution (start script, task file, status files, git branch)."""
from __future__ import annotations

import os
import re
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .model import StatusFile
from .paths import basename
from .redact import redact


@dataclass
class RunInfo:
    run_dir: Path
    start_script: Path
    task_file: Optional[Path]
    role: Optional[str]
    worktree: Optional[str]


def _clean_start_command(cmd: str) -> Optional[str]:
    cmd = (cmd or "").strip()
    if not cmd:
        return None
    cmd = cmd.strip("\"'")
    cmd = re.sub(r";\s*exec\s+\w+\s*$", "", cmd).strip()
    try:
        parts = shlex.split(cmd)
    except ValueError:
        parts = cmd.split()
    parts = [p for p in parts if p not in ("bash", "sh", "zsh")]
    for p in parts:
        if re.search(r"start[^/]*\.sh$", p):
            return p
    return None


def parse_script(script: Path) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Return (worktree, task_path, claude_name) from a start script."""
    try:
        text = script.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, None, None
    wt = None
    m = re.search(r'^\s*cd\s+"?([^"\n]+?)"?\s*$', text, re.M)
    if m:
        wt = m.group(1)
    task = None
    m = re.search(r'\$\(cat\s+"?([^")\s]+)"?\)', text)
    if m:
        task = m.group(1)
    name = None
    m = re.search(r'--name\s+(?:"([^"]*)"|\'([^\']*)\'|(\S+))', text)
    if m:
        name = m.group(1) or m.group(2) or m.group(3)
    return wt, task, name


def _build(script: Path) -> RunInfo:
    wt, task, _name = parse_script(script)
    run_dir = script.parent
    task_file = None
    if task:
        t = Path(os.path.expandvars(task.replace("~", str(Path.home()), 1)))
        if not t.is_absolute():
            t = run_dir / t
        task_file = t if t.exists() else None
    role = None
    if task_file:
        m = re.match(r"task-(.+)\.md$", task_file.name)
        role = m.group(1) if m else None
    return RunInfo(run_dir, script, task_file, role, wt)


def resolve_run(name: str, claude_name: Optional[str], pane, roots: list[Path]) -> Optional[RunInfo]:
    cand = _clean_start_command(getattr(pane, "start_command", "") or "") if pane else None
    if cand:
        p = Path(cand)
        if not p.is_absolute():
            p = Path(getattr(pane, "start_path", "") or "") / cand
        p = Path(os.path.normpath(p))
        if p.is_file() and re.match(r"start.*\.sh$", p.name):
            return _build(p)
    wanted = {n for n in (claude_name, name) if n}
    if not wanted:
        return None
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        for pattern in ("*/start*.sh", "*/*/start*.sh", "*/*/*/start*.sh"):
            for s in sorted(root.glob(pattern)):
                if "node_modules" in s.parts:
                    continue
                if parse_script(s)[2] in wanted:
                    return _build(s)
    return None


def task_heading(path: Path) -> Optional[str]:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                line = re.sub(r"^#+\s*", "", line)
                line = re.sub(r"^Task(?:\s*\([^)]*\))?\s*:\s*", "", line)
                return line or None
    except OSError:
        return None
    return None


def status_files(run_dir: Path, role: Optional[str]) -> list[StatusFile]:
    names = [f"DONE-{role}", f"REPORT-{role}.md", f"critic-output-{role}.md"] if role else ["DONE", "REPORT.md"]
    res = []
    for n in names:
        p = Path(run_dir) / n
        if not p.is_file():
            continue
        first = None
        if n.startswith("DONE"):
            try:
                first = _cut(redact(p.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0]), 60) if p.stat().st_size else ""
            except (OSError, IndexError):
                first = ""
        res.append(StatusFile(n, int(p.stat().st_mtime), first))
    return res


def git_branch(cwd: str) -> Optional[str]:
    if not cwd or not os.path.isdir(cwd):
        return None
    try:
        r = subprocess.run(["git", "-C", cwd, "branch", "--show-current"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=2)
        return r.stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _cut(s: str, n: int = 60) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


def summarize(run: Optional[RunInfo], cwd: str, branch: Optional[str], fallback: str) -> str:
    if run and run.task_file:
        h = task_heading(run.task_file)
        if h:
            return _cut(redact(h))
    if cwd:
        base = basename(cwd)
        if base:
            return _cut(redact(f"{base} @ {branch}" if branch else base))
    return _cut(redact(fallback))
