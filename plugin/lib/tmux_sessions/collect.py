"""Join tmux + registry + /proc + run info into SessionInfo objects."""
from __future__ import annotations

import fnmatch
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import procs, runinfo
from .model import ClaudeInfo, PaneInfo, SessionInfo, TranscriptRef
from .redact import redact
from .registry import RegistryEntry, load_registry, pane_id_of
from .state import SHELLS, classify
from .tmux import Tmux

ORDER = {"active": 0, "waiting": 1, "idle": 2, "no-claude": 3}


def default_roots() -> list[Path]:
    """Run roots: TMUX_SESSIONS_RUN_ROOTS (colon-separated), else ~/projects."""
    raw = os.environ.get("TMUX_SESSIONS_RUN_ROOTS")
    if raw:
        return [Path(p).expanduser() for p in raw.split(":") if p]
    return [Path.home() / "projects"]


@dataclass
class Deps:
    tmux: object = field(default_factory=Tmux)
    claude_home: Path = field(default_factory=lambda: Path(os.environ.get("TMUX_SESSIONS_CLAUDE_HOME", str(Path.home() / ".claude"))))
    proc: Path = field(default_factory=lambda: Path(os.environ.get("TMUX_SESSIONS_PROC", "/proc")))
    roots: list = field(default_factory=default_roots)
    now: Callable[[], float] = time.time
    etime: Callable[[int], Optional[int]] = procs.etime_seconds
    branch: Callable[[str], Optional[str]] = runinfo.git_branch

    @classmethod
    def default(cls) -> "Deps":
        return cls()


def match_filter(name: str, f: str) -> bool:
    n, f = name.lower(), f.lower()
    if "*" in f or "?" in f:
        return fnmatch.fnmatchcase(n, f)
    return f in n


def slug(cwd: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def _secs(ms) -> Optional[int]:
    if ms is None:
        return None
    try:
        v = int(ms)
    except (TypeError, ValueError):
        return None
    return v // 1000 if v > 10**11 else v


def _choose(entries: list, pane, proc: Path):
    """Several registry entries can share a pane (e.g. a `claude -p` child inherits $TMUX_PANE):
    prefer the shallowest claude in the pane's process tree, else the oldest pid."""
    if len(entries) == 1:
        return entries[0]
    top = procs.find_claude_descendant(pane.pane_pid, proc)
    for e in entries:
        if e.pid == top:
            return e
    return min(entries, key=lambda e: e.pid)


def _pick_pane(panes: list, reg_by_pane: dict, name: str, proc: Path):
    mine = [p for p in panes if p.session == name]
    if not mine:
        return None, None
    active = next((p for p in mine if p.window_active and p.pane_active), mine[0])
    if active.pane_id in reg_by_pane:
        return active, _choose(reg_by_pane[active.pane_id], active, proc)
    for p in mine:
        if p.pane_id in reg_by_pane:
            return p, _choose(reg_by_pane[p.pane_id], p, proc)
    return active, None


def _transcript(deps: Deps, cwd: str, session_id: str) -> Optional[TranscriptRef]:
    if not cwd or not session_id:
        return None
    p = Path(deps.claude_home) / "projects" / slug(cwd) / f"{session_id}.jsonl"
    try:
        st = p.stat()
    except OSError:
        return None
    return TranscriptRef(str(p), st.st_size, int(st.st_mtime))


def _build(sess, panes, reg_by_pane, reg_by_pid, deps: Deps, with_screen: bool) -> SessionInfo:
    pane, entry = _pick_pane(panes, reg_by_pane, sess.name, deps.proc)
    claude_pid = entry.pid if entry else None
    if pane and entry is None:
        d = procs.find_claude_descendant(pane.pane_pid, deps.proc)
        if d:
            claude_pid = d
            entry = reg_by_pid.get(d)
    screen = ""
    if pane:
        try:
            screen = deps.tmux.capture(pane.pane_id)
        except Exception:
            screen = ""
    has_claude = claude_pid is not None
    cmd = pane.current_command if pane else ""
    st = classify(entry.status if entry else None, screen, cmd, has_claude=has_claude)
    detail = st.detail
    claude = None
    if has_claude:
        argv = procs.cmdline(claude_pid, deps.proc)
        claude = ClaudeInfo(
            pid=claude_pid,
            session_id=entry.session_id if entry else "",
            name=entry.name if entry else None,
            status=entry.status if entry else None,
            status_updated_at=_secs(entry.status_updated_at) if entry else None,
            etime_sec=deps.etime(claude_pid),
            rc=procs.has_remote_control(argv),
        )
    cwd = (entry.cwd if entry and entry.cwd else (pane.current_path if pane else "")) or ""
    run = runinfo.resolve_run(sess.name, claude.name if claude else None, pane, deps.roots) if pane else None
    branch = deps.branch(cwd)
    summary = runinfo.summarize(run, cwd, branch, (claude.name if claude and claude.name else sess.name))
    sf = runinfo.status_files(run.run_dir, run.role) if run else []
    tr = _transcript(deps, cwd, claude.session_id) if claude else None
    last = max([sess.activity] + ([claude.status_updated_at] if claude and claude.status_updated_at else []) + ([tr.mtime] if tr else []))
    info = SessionInfo(
        name=sess.name, created_at=sess.created, activity_at=sess.activity, attached=sess.attached,
        pane=PaneInfo(pane.pane_id, pane.pane_pid, pane.current_path, pane.current_command) if pane else None,
        claude=claude, state=st.state, state_detail=detail, summary=summary,
        run_dir=str(run.run_dir) if run else None, start_script=str(run.start_script) if run else None,
        task_file=str(run.task_file) if run and run.task_file else None,
        status_files=sf, branch=branch, transcript=tr, cwd=cwd, last_activity=last,
    )
    if with_screen:
        tail = [l.rstrip() for l in redact(screen).splitlines() if l.strip()][-15:]
        info.screen_tail = tail
    return info


def _snapshot(deps: Deps):
    sessions = deps.tmux.list_sessions()
    panes = deps.tmux.list_panes()
    reg = load_registry(deps.claude_home, deps.proc)
    reg_by_pane: dict = {}
    for e in reg:
        pid_ = pane_id_of(e.tmux_target)
        if pid_:
            reg_by_pane.setdefault(pid_, []).append(e)
    reg_by_pid = {e.pid: e for e in reg}
    return sessions, panes, reg_by_pane, reg_by_pid


def collect(filter: Optional[str] = None, deps: Optional[Deps] = None) -> list[SessionInfo]:
    deps = deps or Deps.default()
    sessions, panes, rbp, rbpid = _snapshot(deps)
    if filter:
        sessions = [s for s in sessions if match_filter(s.name, filter)]
    with ThreadPoolExecutor(8) as ex:
        infos = list(ex.map(lambda s: _build(s, panes, rbp, rbpid, deps, False), sessions))
    infos.sort(key=lambda i: (ORDER[i.state], -i.last_activity, i.name))
    return infos


def collect_one(name: str, deps: Optional[Deps] = None) -> Optional[SessionInfo]:
    deps = deps or Deps.default()
    sessions, panes, rbp, rbpid = _snapshot(deps)
    for s in sessions:
        if s.name == name:
            return _build(s, panes, rbp, rbpid, deps, True)
    return None
