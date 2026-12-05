"""Text rendering for list and detail views (ANSI optional)."""
from __future__ import annotations

import os
import time
from typing import Optional

from .ansi import Paint, use_color  # noqa: F401  (use_color re-exported)
from .model import SessionInfo
from .timefmt import fmt_duration

ICON = {"active": "●", "waiting": "◐", "idle": "○", "no-claude": "✕", "unknown": "?"}


def state_label(i: SessionInfo) -> str:
    d = i.state_detail
    if i.state == "active":
        return "active"
    if i.state == "waiting":
        return f"waiting: {d}" if d else "waiting"
    if i.state == "idle":
        return "idle (draft)" if d and d.startswith("draft") else "idle"
    if i.state == "unknown":
        return "unknown"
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
    text = (f"{n} {'session' if n == 1 else 'sessions'} · {c['active']} active"
            f" · {c['waiting']} waiting · {c['idle']} idle"
            f" · {c['no-claude']} no claude")
    return text + (f" · {c['unknown']} unknown" if c["unknown"] else "")


def cost_label(c: Optional[dict]) -> str:
    """Dollar value, prefixed with ~ when any part is estimated and followed by + when incomplete."""
    if not c or c.get("usd") is None:
        return "?"
    return ("~" if c.get("estimated") else "") + f"${c['usd']:.2f}" + ("+" if c.get("incomplete") else "")


def context_label(c: Optional[dict]) -> str:
    if not c or c.get("percent") is None:
        return "?"
    return f"~{c['percent']:.0f}%"


def context_bar(c: dict, cells: int = 20) -> str:
    if c.get("percent") is None:
        return f"~{c['tokens'] / 1000:.0f}k tokens, window unknown (approximate)"
    full = min(cells, round(c["percent"] * cells / 100))
    return (f"[{'█' * full}{'░' * (cells - full)}] ~{c['percent']:.0f}% (approximate)"
            f" · {c['tokens'] / 1000:.0f}k of {c['assumedWindow'] / 1000:.0f}k tokens")


def subagent_label(a: Optional[dict]) -> str:
    if not a or not a.get("total"):
        return "none"
    parts = [f"{a['total']} total"]
    for key, word in (("running", "running"), ("completed", "completed"), ("asyncLaunched", "launched in background"),
                      ("failed", "failed"), ("unknown", "unknown")):
        if a.get(key):
            parts.append(f"{a[key]} {word}")
    return " · ".join(parts)


def _columns(sessions: list) -> list:
    """Optional table columns: (title, cell values). Only offered when there is data to show."""
    cols = []
    if any(s.reason != "unknown" for s in sessions):
        cols.append(("WHY", [_cut(s.reason, 30) for s in sessions]))
    if any(s.cost for s in sessions):
        cols.append(("COST", [cost_label(s.cost) for s in sessions]))
    if any(s.context for s in sessions):
        cols.append(("CTX", [context_label(s.context) for s in sessions]))
    return cols


def render_table(sessions: list, color: bool, width: int, now: Optional[float] = None, env=None) -> str:
    p = Paint(color, env)
    rows = [(s, state_label(s), time_label(s, now), "RC" if s.claude and s.claude.rc else "?" if s.claude and not s.claude.rc_known else "—") for s in sessions]
    w_name = max([len("SESSION")] + [len(r[0].name) for r in rows])
    w_state = max([len("STATE")] + [len(r[1]) for r in rows])
    w_time = max([len("TIME")] + [len(r[2]) for r in rows])
    fixed = 2 + w_name + 2 + w_state + 2 + w_time + 2 + 2 + 2
    cols = []
    for title, cells in _columns(sessions):  # dropped when the summary would get too narrow
        w = max([len(title)] + [len(c) for c in cells])
        if width - fixed - w - 2 >= 20:
            cols.append((title, cells, w))
            fixed += w + 2
    w_sum = max(10, width - fixed)
    extra = "".join(_pad(t, w) + "  " for t, _c, w in cols)
    out = [p.dim("  " + _pad("SESSION", w_name) + "  " + _pad("STATE", w_state) + "  " + _pad("TIME", w_time) + "  RC  " + extra + "SUMMARY")]
    for n, (s, st, tm, rc) in enumerate(rows):
        icon = p.fg(s.state, ICON[s.state])
        name = p.bold(_pad(_cut(s.name, w_name), w_name))
        state = p.fg(s.state, _pad(st, w_state))
        rcs = p.fg("rc", rc) if rc == "RC" else p.dim(rc)
        more = "".join(_pad(cells[n], w) + "  " for _t, cells, w in cols)
        out.append(f"{icon} {name}  {state}  {_pad(tm, w_time)}  {rcs}  {more}{_cut(s.summary, w_sum)}")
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
    L.append(H("Reason"))
    L.append(f"  {i.reason}" + (f" (source: {i.reason_source})" if i.reason_source != "none" else ""))
    if i.pending_tools:
        L.append(f"  tool calls without a result: {', '.join(i.pending_tools[:6])}")
    if i.queued_prompts:
        L.append(f"  queued prompts: {i.queued_prompts}")
    L.append(H("Time"))
    times = []
    if i.pane and i.created_at:
        times.append(f"tmux: {fmt_duration(max(0, int(now - i.created_at)))}")
    if i.claude and i.claude.etime_sec is not None:
        times.append(f"claude: {fmt_duration(i.claude.etime_sec)}")
    if i.duration_sec is not None:
        times.append(f"session: {fmt_duration(i.duration_sec)}")
    if i.idle_sec is not None:
        times.append(f"idle: {fmt_duration(i.idle_sec)}")
    L.append("  " + (" · ".join(times) or "unavailable"))
    L.append(H("Cost"))
    if i.cost:
        c = i.cost
        note = {"cost-state": "recorded", "cost-state+estimate": "recorded plus estimate", "estimate": "estimated"}[c["source"]]
        L.append(f"  {cost_label(c)} ({note}" + (", incomplete" if c["incomplete"] else "") + ")")
        for model, row in sorted(c["models"].items()):
            L.append(f"  {model}: ${row['costUsd']:.2f}" + (" (includes estimate)" if row["estimated"] else ""))
        sa = c["subagents"]
        if sa["transcripts"] and sa["estimatedUsd"] is not None:
            L.append(f"  of which subagents: ~${sa['estimatedUsd']:.2f} (estimated from {sa['transcripts']} transcripts)")
    else:
        L.append("  unavailable")
    L.append(H("Context (approximate)"))
    L.append("  " + (context_bar(i.context) if i.context else "unavailable"))
    L.append(H("Subagents"))
    L.append(f"  {subagent_label(i.subagents)}")
    for a in (i.subagents or {}).get("items", [])[:5]:
        L.append("  " + _cut(f"{a['state']}: {a['description'] or a['id'] or '?'}", max(10, width - 2)))
    if i.subagents and i.subagents["running"]:
        L.append(p.dim("  running state can lag behind"))
    L.append(H("Files"))
    if i.files:
        more = f" (+{i.files_total - len(i.files)} more)" if i.files_total > len(i.files) else ""
        L.append("  " + _cut(", ".join(i.files) + more, max(10, width - 2)))
    else:
        L.append("  none")
    L.append(H("Remote Control"))
    rc = "off"
    if not i.claude:
        rc = "—"
    elif not i.claude.rc_known:
        rc = "unknown (process arguments not readable; install psutil)"
    L.append("  " + (p.fg("rc", "on") if i.claude and i.claude.rc else rc))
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
