"""Text rendering for list and detail views (ANSI optional)."""
from __future__ import annotations

import os
import time
from typing import Optional

from .ansi import Paint, use_color  # noqa: F401  (use_color re-exported)
from .model import SessionInfo
from .timefmt import fmt_duration

ICON = {"active": "●", "waiting": "◐", "idle": "○", "no-claude": "✕"}


def state_label(i: SessionInfo) -> str:
    d = i.state_detail
    if i.state == "active":
        return "active"
    if i.state == "waiting":
        return f"waiting: {d}" if d else "waiting"
    if i.state == "idle":
        return "idle (draft)" if d and d.startswith("draft") else "idle"
    return f"no claude ({d})" if d else "no claude"


def time_label(i: SessionInfo, now: Optional[float] = None) -> str:
    now = now or time.time()
    tm = fmt_duration(max(0, int(now - i.created_at))) if i.created_at else "?"
    if i.claude and i.claude.etime_sec is not None:
        if abs((now - i.created_at) - i.claude.etime_sec) > 60:
            return f"{tm}/{fmt_duration(i.claude.etime_sec)}"
    return tm


def _pad(s: str, n: int) -> str:
    return s + " " * max(0, n - len(s))


def _cut(s: str, n: int) -> str:
    if n <= 0:
        return ""
    return s if len(s) <= n else s[: max(0, n - 1)] + "…"


def footer(sessions: list) -> str:
    c = {k: sum(1 for s in sessions if s.state == k) for k in ICON}
    n = len(sessions)
    return (f"{n} {'session' if n == 1 else 'sessions'} · {c['active']} active"
            f" · {c['waiting']} waiting · {c['idle']} idle"
            f" · {c['no-claude']} no claude")


def render_table(sessions: list, color: bool, width: int, now: Optional[float] = None, env=None) -> str:
    p = Paint(color, env)
    rows = [(s, state_label(s), time_label(s, now), "RC" if s.claude and s.claude.rc else "—") for s in sessions]
    w_name = max([len("SESSION")] + [len(r[0].name) for r in rows])
    w_state = max([len("STATE")] + [len(r[1]) for r in rows])
    w_time = max([len("TIME")] + [len(r[2]) for r in rows])
    fixed = 2 + w_name + 2 + w_state + 2 + w_time + 2 + 2 + 2
    w_sum = max(10, width - fixed)
    out = [p.dim("  " + _pad("SESSION", w_name) + "  " + _pad("STATE", w_state) + "  " + _pad("TIME", w_time) + "  RC  SUMMARY")]
    for s, st, tm, rc in rows:
        icon = p.fg(s.state, ICON[s.state])
        name = p.bold(_pad(_cut(s.name, w_name), w_name))
        state = p.fg(s.state, _pad(st, w_state))
        rcs = p.fg("rc", rc) if rc == "RC" else p.dim(rc)
        out.append(f"{icon} {name}  {state}  {_pad(tm, w_time)}  {rcs}  {_cut(s.summary, w_sum)}")
    out.append(footer(sessions))
    return "\n".join(out)


def _age(ts: Optional[int], now: float) -> str:
    return fmt_duration(max(0, int(now - ts))) + " ago" if ts else "?"


def _home(path: Optional[str]) -> str:
    if not path:
        return "—"
    h = os.path.expanduser("~")
    return "~" + path[len(h):] if path.startswith(h) else path


def render_detail(i: SessionInfo, color: bool, width: int, now: Optional[float] = None, env=None) -> str:
    p = Paint(color, env)
    now = now or time.time()
    H = lambda t: p.bold(t)
    L = []
    L.append(f"{p.fg(i.state, ICON[i.state])} {p.bold(i.name)}  {p.fg(i.state, state_label(i))}")
    L.append("")
    L.append(H("Summary"))
    L.append(f"  {i.summary}")
    L.append(H("State"))
    upd = f" · updated {_age(i.claude.status_updated_at, now)}" if i.claude and i.claude.status_updated_at else ""
    L.append(f"  {state_label(i)}{upd}")
    L.append(H("Time"))
    L.append(f"  tmux: {fmt_duration(max(0, int(now - i.created_at)))}" + (f" · claude: {fmt_duration(i.claude.etime_sec)}" if i.claude and i.claude.etime_sec is not None else ""))
    L.append(H("Remote Control"))
    L.append("  " + (p.fg("rc", "on") if i.claude and i.claude.rc else "off" if i.claude else "—"))
    L.append(H("Run directory"))
    L.append(f"  {_home(i.run_dir)}")
    if i.start_script:
        L.append(f"  script: {_home(i.start_script)}")
    if i.task_file:
        L.append(f"  task:   {_home(i.task_file)}")
    L.append(H("Worktree"))
    L.append(f"  {_home(i.cwd)}" + (f" @ {i.branch}" if i.branch else ""))
    L.append(H("Status files"))
    if i.status_files:
        for f in i.status_files:
            extra = f" · {f.first_line}" if f.first_line else ""
            L.append(f"  {f.name} · {_age(f.mtime, now)}{extra}")
    else:
        L.append("  —")
    L.append(H("Transcript"))
    if i.transcript:
        L.append(f"  {_home(i.transcript.path)} · {i.transcript.size_bytes / 1024:.0f} KB")
    else:
        L.append("  —")
    L.append(H("Screen"))
    for l in (i.screen_tail or []):
        L.append(p.dim("  " + _cut(l, max(10, width - 2))))
    return "\n".join(L)
