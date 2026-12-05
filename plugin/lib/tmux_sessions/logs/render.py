"""Colored (or plain) rendering of LogEvents."""
from __future__ import annotations

import os
import re
import textwrap
from datetime import datetime
from typing import Iterable, Iterator, Mapping, Optional

from ..ansi import Paint
from ..redact import redact
from .model import LogEvent, Marker
from .query import parse_ts

PLAIN_LABEL = {"user": "[YOU]", "assistant": "[CLAUDE]", "system": "[SYSTEM]"}
IND = 9


class Theme:
    def __init__(self, paint: Paint):
        self.p = paint
        self.color = paint.enabled

    @classmethod
    def detect(cls, color: bool, env: Mapping) -> "Theme":
        return cls(Paint(color, env))


def _hhmm(ts: str) -> str:
    d = parse_ts(ts) if ts else None
    return d.astimezone().strftime("%H:%M") if d else "     "


def _wrap(text: str, width: int, indent: int) -> list[str]:
    out = []
    w = max(20, width - indent)
    lines = text.strip("\n").split("\n")
    for para in lines:
        lead = re.match(r"\s*", para).group(0)
        if not para.strip():
            out.append("")
            continue
        out.extend(textwrap.wrap(para.strip(), w, initial_indent=lead, subsequent_indent=lead) or [""])
    return [(" " * indent + l).rstrip() for l in out]


def _highlight(line: str, search: Optional[str], t: Theme) -> str:
    if not search or not t.color:
        return line
    return re.sub(re.escape(search), lambda m: t.p.underline(m.group(0)), line, flags=re.I)


def _label(ev: LogEvent, t: Theme) -> str:
    p = t.p
    if ev.kind == "user":
        return p.inv("user", " ▶ YOU ") if t.color else PLAIN_LABEL["user"]
    if ev.kind == "assistant":
        short = (ev.model or "").replace("claude-", "").split("-")[0]
        txt = "◆ CLAUDE" + (f" · {short}" if short else "")
        return p.fg("assistant", txt, bold=True) if t.color else "[CLAUDE]" + (f" {short}" if short else "")
    if ev.kind == "system":
        return p.fg("system", "■ SYSTEM", bold=True) if t.color else PLAIN_LABEL["system"]
    return ""


def _result_line(r: LogEvent, t: Theme) -> str:
    n = r.extra_lines
    if r.sub == "orphan":
        return t.p.dim(f"↳ result of an earlier call ({(r.tool_id or '')[-6:]})")
    if r.is_error:
        txt = f"↳ error · {n} {'line' if n == 1 else 'lines'}"
        return t.p.fg("error", txt) if t.color else "[result] " + txt
    txt = "↳ ok" + (f" · {n} lines" if n > 1 else "")
    return t.p.dim(txt) if t.color else "[result] " + txt


def render_header(src, info, theme: Theme, extra: str = "") -> str:
    p = theme.p
    where = {"transcript": "transcript", "transcript-by-title": "transcript (by title)", "screen": "screen (approximate)"}[src.kind]
    if src.kind == "screen" and not src.pane_id:
        where = "no transcript"
    size = ""
    if src.path:
        try:
            size = f" · {os.path.getsize(src.path) // 1024} KB"
        except OSError:
            pass
    rc = " · RC on" if info.claude and info.claude.rc else ""
    txt = f"── {info.name} · {where}{size}{rc}{extra} ──"
    return p.bold(txt)


def render_events(events: Iterable, theme: Theme, width: int, tools: str = "collapsed", expand: Optional[set] = None,
                  tool_lines: int = 20, search: Optional[str] = None, subs: Optional[dict] = None,
                  children: Optional[dict] = None) -> Iterator[str]:
    t, p = theme, theme.p
    expand = expand or set()
    subs = subs or {}
    children = children or {}
    last_msg = None
    first = True
    pending_call: Optional[LogEvent] = None

    def tool_expanded(ev):
        return tools == "expanded" or (ev.tool_id or "")[-6:] in expand

    for ev in events:
        if isinstance(ev, Marker):
            yield p.dim(f"── {ev.text} ──")
            continue
        hh = p.dim(_hhmm(ev.ts))
        k = ev.kind
        if k in ("user", "system") or (k == "assistant" and ev.msg_id != last_msg) or (k in ("tool_call", "thinking") and ev.msg_id != last_msg and ev.msg_id):
            if not first and not (k == "system" and ev.sub in ("turn", "compaction") and False):
                yield ""
        first = False
        if k == "user":
            last_msg = None
            yield f"{hh}  {_label(ev, t)}"
            for l in _wrap(ev.text, width, IND):
                yield _highlight(l, search, t)
        elif k == "assistant":
            if ev.msg_id != last_msg or ev.msg_id is None:
                yield f"{hh}  {_label(ev, t)}"
            last_msg = ev.msg_id
            for l in _wrap(ev.text, width, IND):
                yield _highlight(l, search, t)
        elif k == "system":
            last_msg = None
            body = ev.text
            if ev.sub in ("turn",):
                yield f"{hh}  {_label(ev, t)}  {p.fg('system', body)}"
            else:
                yield f"{hh}  {_label(ev, t)}"
                for l in _wrap(body, width, IND):
                    yield p.fg("system", l) if t.color else l
        elif k == "thinking":
            if ev.msg_id != last_msg:
                yield f"{hh}  {p.fg('assistant', '◆ CLAUDE', bold=True) if t.color else '[CLAUDE]'}"
            last_msg = ev.msg_id
            for l in _wrap("… thinking: " + ev.text, width, IND):
                yield p.fg("dim", l, italic=True) if t.color else l
        elif k == "tool_call":
            if tools == "hidden":
                continue
            if ev.msg_id != last_msg:
                yield f"{hh}  {_label(LogEvent(0, ev.ts, 'assistant', '', msg_id=ev.msg_id, model=ev.model), t)}"
            last_msg = ev.msg_id
            idx = f"[{(ev.tool_id or '')[-6:]}]"
            body = f"⚙ {ev.tool}  {ev.text}"
            room = max(10, width - IND - len(idx) - 3)
            body = body if len(body) <= room else body[: room - 1] + "…"
            line = f"{' ' * 7}{p.fg('tool', body.ljust(room), dim=True) if t.color else '[tool] ' + body.ljust(room)}  {p.dim(idx)}"
            yield line
            ref = subs.get(ev.tool_id)
            if ref is not None:
                kids = children.get(ev.tool_id)
                n = len(kids) if kids is not None else None
                yield " " * IND + p.dim(f"⧉ subagent: {ref.description}" + (f" ({n} messages)" if n is not None else ""))
                for kid in kids or []:
                    for l in render_events([kid], t, width - 4, tools, expand, tool_lines, search):
                        yield "    " + l
            if tool_expanded(ev) and ev.detail:
                for l in ev.detail.splitlines()[:40]:
                    yield p.dim(" " * IND + l)
        elif k == "tool_result":
            if tools == "hidden":
                continue
            yield " " * IND + _result_line(ev, t)
            if (tools == "expanded" or (ev.tool_id or "")[-6:] in expand) and ev.text:
                body = ev.text[:4000]
                ls = body.splitlines()
                for l in ls[:tool_lines]:
                    yield p.dim(" " * (IND + 2) + l)
                rest = max(ev.extra_lines, len(ls)) - tool_lines
                if rest > 0 or len(ev.text) > 4000:
                    yield p.dim(" " * (IND + 2) + f"… +{max(rest, 1)} lines")
        elif k == "meta":
            yield p.dim(f"{hh}  · meta  " + ev.text.replace("\n", " ")[: width - 20])
