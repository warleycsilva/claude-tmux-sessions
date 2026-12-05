"""Join registry + transcripts (core) with optional tmux and run info into SessionInfo objects."""
from __future__ import annotations

import fnmatch
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import insights, procs, runinfo, transcript
from .model import ClaudeInfo, PaneInfo, SessionInfo, TranscriptRef
from .paths import basename, find_transcript, slug  # noqa: F401  (slug re-exported)
from .redact import redact
from .registry import RegistryEntry, load_registry, pane_id_of
from .state import classify, classify_registry, screen_busy, screen_dialog
from .tmux import Tmux, TmuxAbsent

ORDER = {"active": 0, "waiting": 1, "idle": 2, "unknown": 3, "no-claude": 4}


def default_roots() -> list[Path]:
    """Run roots: TMUX_SESSIONS_RUN_ROOTS (separated by the platform path separator), else ~/projects."""
    raw = os.environ.get("TMUX_SESSIONS_RUN_ROOTS")
    if raw:
        return [Path(p).expanduser() for p in raw.split(os.pathsep) if p]
    return [Path.home() / "projects"]


@dataclass
class Deps:
    tmux: object = field(default_factory=Tmux)
    claude_home: Path = field(default_factory=lambda: Path(os.environ.get("TMUX_SESSIONS_CLAUDE_HOME", str(Path.home() / ".claude"))))
    proc: Path = field(default_factory=lambda: Path(os.environ.get("TMUX_SESSIONS_PROC") or procs.DEFAULT_PROC))
    roots: list = field(default_factory=default_roots)
    now: Callable[[], float] = time.time
    etime: Optional[Callable[[int], Optional[int]]] = None  # None: ask the process backend
    branch: Callable[[str], Optional[str]] = runinfo.git_branch

    @classmethod
    def default(cls) -> "Deps":
        return cls()


def match_filter(name: str, f: str) -> bool:
    n, f = name.lower(), f.lower()
    if "*" in f or "?" in f:
        return fnmatch.fnmatchcase(n, f)
    return f in n


def _secs(ms) -> Optional[int]:
    if ms is None:
        return None
    try:
        v = int(ms)
    except (TypeError, ValueError):
        return None
    return v // 1000 if v > 10**11 else v


def _choose(entries: list, pane, system):
    """Several registry entries can share a pane (e.g. a `claude -p` child inherits $TMUX_PANE):
    prefer the shallowest claude in the pane's process tree, else the oldest pid."""
    if len(entries) == 1:
        return entries[0]
    top = system.find_claude(pane.pane_pid)
    for e in entries:
        if e.pid == top:
            return e
    return min(entries, key=lambda e: e.pid)


def _pick_pane(panes: list, reg_by_pane: dict, name: str, system):
    mine = [p for p in panes if p.session == name]
    if not mine:
        return None, None
    active = next((p for p in mine if p.window_active and p.pane_active), mine[0])
    if active.pane_id in reg_by_pane:
        return active, _choose(reg_by_pane[active.pane_id], active, system)
    for p in mine:
        if p.pane_id in reg_by_pane:
            return p, _choose(reg_by_pane[p.pane_id], p, system)
    return active, None


def _claude(pid: int, entry: Optional[RegistryEntry], deps: Deps, system) -> ClaudeInfo:
    argv = system.cmdline(pid)  # only used for the Remote Control flag
    return ClaudeInfo(
        pid=pid,
        session_id=entry.session_id if entry else "",
        name=entry.name if entry else None,
        status=entry.status if entry else None,
        status_updated_at=_secs(entry.status_updated_at) if entry else None,
        etime_sec=(deps.etime or system.etime)(pid),
        rc=procs.has_remote_control(argv or []),
        rc_known=argv is not None,
    )


def _facts(info: SessionInfo, entry: Optional[RegistryEntry], path: Optional[Path], deps: Deps,
           screen: str, waiting_for: Optional[str]) -> None:
    """Fill the fields derived from the transcript, the registry and the screen."""
    now = deps.now()
    claude = info.claude
    s = transcript.scan(path) if path else transcript.Scan()
    started = _secs(entry.started_at) if entry else None
    pending = s.pending_tools(since=started or 0)
    queued = s.queued_prompts(since=started or 0) if path else None
    status = claude.status if claude else None
    info.pending_tools = [redact(n) for n in pending]
    info.queued_prompts = queued
    info.reason, info.reason_source = insights.reason(
        info.state, info.state_detail, status, waiting_for,
        screen_dialog(status, screen), screen_busy(screen), pending, queued or 0)
    if claude:
        if started:
            info.duration_sec, info.duration_source = max(0, int(now - started)), "registry"
        elif claude.etime_sec is not None:
            info.duration_sec, info.duration_source = claude.etime_sec, "process"
        if status == "idle" and entry:
            since = _secs(entry.status_updated_at or entry.updated_at)
            info.idle_sec = max(0, int(now - since)) if since else None
    if info.duration_sec is None and s.cost_state and isinstance(s.cost_state.get("totalDuration"), (int, float)):
        info.duration_sec, info.duration_source = int(s.cost_state["totalDuration"] // 1000), "cost-state"
    if not path:
        return
    children = transcript.subagent_files(path, s.messages, s.cost_state_ts)
    info.cost = insights.cost(s, children)
    info.context = insights.context(s)
    info.subagents = insights.subagents(s, children, claude is not None, now)
    if not info.branch and s.branch:
        info.branch, info.branch_source = redact(s.branch), "transcript"
    names = list(reversed(list(s.files)))
    info.files, info.files_total = names[: transcript.FILES_KEPT], len(names)


def _locate(deps: Deps, claude: Optional[ClaudeInfo], cwd: str) -> tuple[Optional[Path], Optional[TranscriptRef]]:
    p = find_transcript(deps.claude_home, claude.session_id, cwd) if claude else None
    if p is None:
        return None, None
    try:
        st = p.stat()
    except OSError:
        return None, None
    return p, TranscriptRef(str(p), st.st_size, int(st.st_mtime))


def _branch(deps: Deps, cwd: str) -> tuple[Optional[str], Optional[str]]:
    live = deps.branch(cwd)
    return live, "git" if live else None


def _build(sess, panes, reg_by_pane, reg_by_pid, deps: Deps, with_screen: bool) -> SessionInfo:
    system = procs.backend(deps.proc)
    pane, entry = _pick_pane(panes, reg_by_pane, sess.name, system)
    claude_pid = entry.pid if entry else None
    if pane and entry is None:
        d = system.find_claude(pane.pane_pid)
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
    claude = _claude(claude_pid, entry, deps, system) if has_claude else None
    cwd = (entry.cwd if entry and entry.cwd else (pane.current_path if pane else "")) or ""
    path, tr = _locate(deps, claude, cwd)
    run = runinfo.resolve_run(sess.name, claude.name if claude else None, pane, deps.roots) if pane else None
    branch, branch_source = _branch(deps, cwd)
    sf = runinfo.status_files(run.run_dir, run.role) if run else []
    last = max([sess.activity] + ([claude.status_updated_at] if claude and claude.status_updated_at else []) + ([tr.mtime] if tr else []))
    info = SessionInfo(
        name=sess.name, created_at=sess.created, activity_at=sess.activity, attached=sess.attached,
        pane=PaneInfo(pane.pane_id, pane.pane_pid, pane.current_path, pane.current_command) if pane else None,
        claude=claude, state=st.state, state_detail=st.detail, summary="",
        run_dir=str(run.run_dir) if run else None, start_script=str(run.start_script) if run else None,
        task_file=str(run.task_file) if run and run.task_file else None,
        status_files=sf, branch=branch, transcript=tr, cwd=cwd, last_activity=last, branch_source=branch_source,
    )
    _facts(info, entry, path, deps, screen, entry.waiting_for if entry else None)
    info.summary = runinfo.summarize(run, cwd, info.branch, (claude.name if claude and claude.name else sess.name))
    if with_screen:
        tail = [l.rstrip() for l in redact(screen).splitlines() if l.strip()][-15:]
        info.screen_tail = tail
    return info


def _build_core(name: str, entry: RegistryEntry, deps: Deps) -> SessionInfo:
    """A session known only from the registry and its transcript (no tmux pane)."""
    system = procs.backend(deps.proc)
    claude = _claude(entry.pid, entry, deps, system)
    cwd = entry.cwd
    path, tr = _locate(deps, claude, cwd)
    if not cwd and path:
        cwd = transcript.scan(path).cwd or ""
    st = classify_registry(entry.status, entry.waiting_for)
    branch, branch_source = _branch(deps, cwd)
    created = _secs(entry.started_at) or 0
    updated = _secs(entry.updated_at or entry.status_updated_at) or created
    info = SessionInfo(
        name=name, created_at=created, activity_at=updated, attached=False, pane=None, claude=claude,
        state=st.state, state_detail=redact(st.detail) if st.detail else None, summary="", transcript=tr, cwd=cwd,
        last_activity=max(updated, claude.status_updated_at or 0, tr.mtime if tr else 0),
        branch=branch, branch_source=branch_source, source="registry",
    )
    _facts(info, entry, path, deps, "", entry.waiting_for)
    info.summary = runinfo.summarize(None, cwd, info.branch, name)
    return info


def _core_names(entries: list, taken: set) -> list:
    """Stable, unique names for sessions outside tmux."""
    out = []
    used = set(taken)
    for e in sorted(entries, key=lambda e: (e.started_at or 0, e.pid)):
        base = redact(e.name or basename(e.cwd) or e.session_id[:8] or "session")
        name = base
        if name in used:
            name = f"{base}-{e.session_id[:8] or e.pid}"
        if name in used:
            name = f"{base}-{e.pid}"
        used.add(name)
        out.append((name, e))
    return out


def _snapshot(deps: Deps):
    """(tmux sessions, panes, registry by pane, registry by pid, [(name, entry)] outside tmux)."""
    try:
        sessions = deps.tmux.list_sessions() if deps.tmux else []
        panes = deps.tmux.list_panes() if deps.tmux else []
    except TmuxAbsent:
        sessions, panes = [], []
    reg = load_registry(deps.claude_home, deps.proc)
    reg_by_pane: dict = {}
    for e in reg:
        pid_ = pane_id_of(e.tmux_target)
        if pid_:
            reg_by_pane.setdefault(pid_, []).append(e)
    reg_by_pid = {e.pid: e for e in reg}
    system = procs.backend(deps.proc)
    pane_ids = {p.pane_id for p in panes}
    # entries that belong to a listed pane, directly or through its process tree, are not repeated
    covered = {e.pid for e in reg if pane_id_of(e.tmux_target) in pane_ids}
    if any(e.pid not in covered for e in reg):
        covered.update(pid for pid in (system.find_claude(p.pane_pid) for p in panes) if pid)
    outside = _core_names([e for e in reg if e.pid not in covered], {s.name for s in sessions})
    return sessions, panes, reg_by_pane, reg_by_pid, outside


def collect(filter: Optional[str] = None, deps: Optional[Deps] = None) -> list[SessionInfo]:
    deps = deps or Deps.default()
    sessions, panes, rbp, rbpid, outside = _snapshot(deps)
    if filter:
        sessions = [s for s in sessions if match_filter(s.name, filter)]
        outside = [(n, e) for n, e in outside if match_filter(n, filter)]
    with ThreadPoolExecutor(8) as ex:
        infos = list(ex.map(lambda s: _build(s, panes, rbp, rbpid, deps, False), sessions))
        infos += list(ex.map(lambda ne: _build_core(ne[0], ne[1], deps), outside))
    infos.sort(key=lambda i: (ORDER[i.state], -i.last_activity, i.name))
    return infos


def session_names(deps: Optional[Deps] = None) -> list[str]:
    deps = deps or Deps.default()
    sessions, _p, _bp, _bpid, outside = _snapshot(deps)
    return [s.name for s in sessions] + [n for n, _e in outside]


def collect_one(name: str, deps: Optional[Deps] = None) -> Optional[SessionInfo]:
    deps = deps or Deps.default()
    sessions, panes, rbp, rbpid, outside = _snapshot(deps)
    for s in sessions:
        if s.name == name:
            return _build(s, panes, rbp, rbpid, deps, True)
    for n, e in outside:
        if n == name:
            return _build_core(n, e, deps)
    return None
