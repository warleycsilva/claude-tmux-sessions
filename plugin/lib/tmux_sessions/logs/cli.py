"""`tmux-sessions logs` subcommand."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

from .. import collect as C
from ..ansi import use_color
from ..model import SCHEMA_VERSION
from ..redact import redact
from .follow import follow
from .model import HugeLine, LogEvent, Marker, Stats
from .query import BASE_KINDS, Filter, forward_events, page_events, parse_ts, tail_events
from .render import Theme, render_events, render_header
from .source import resolve_source, subagents

ALIAS = {"user": "user", "claude": "assistant", "assistant": "assistant", "system": "system", "tools": "tools"}


def add_logs_args(sp):
    sp.add_argument("name")
    sp.add_argument("--tail", type=int, default=200)
    sp.add_argument("--page", type=int, default=1)
    sp.add_argument("--only")
    sp.add_argument("--tools", choices=["collapsed", "expanded", "hidden"], default="collapsed")
    sp.add_argument("--expand", default="", metavar="ID")
    sp.add_argument("--thinking", action="store_true")
    sp.add_argument("--meta", action="store_true")
    sp.add_argument("--all", action="store_true")
    sp.add_argument("--search", metavar="TEXT")
    sp.add_argument("--errors", action="store_true")
    sp.add_argument("--subagents", action="store_true")
    sp.add_argument("--follow", action="store_true")
    sp.add_argument("--since", metavar="HH:MM")
    sp.add_argument("--until")
    sp.add_argument("--tool-lines", type=int, default=20, dest="tool_lines")
    sp.add_argument("--no-pager", action="store_true", dest="no_pager")
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--color", choices=["auto", "always", "never"], default="auto")


def _when(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    if len(s) <= 5 and ":" in s:
        h, m = s.split(":")
        return datetime.now().astimezone().replace(hour=int(h), minute=int(m), second=0, microsecond=0)
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.astimezone()


def build_filter(a) -> Filter:
    kinds = set(BASE_KINDS)
    if a.only:
        kinds = set()
        for tok in a.only.split(","):
            k = ALIAS.get(tok.strip())
            if k == "tools":
                kinds |= {"tool_call", "tool_result"}
            elif k:
                kinds.add(k)
    return Filter(kinds=kinds, tools_mode=a.tools, thinking=a.thinking, meta=a.meta, everything=a.all,
                  search=a.search, errors_only=a.errors, since=_when(a.since), until=_when(a.until))


def _lines_json(src, info, events, page, stats, tail) -> list:
    hdr = {"type": "header", "schemaVersion": SCHEMA_VERSION, "name": info.name, "source": src.kind, "sizeBytes": os.path.getsize(src.path) if src.path else None,
           "rc": bool(info.claude and info.claude.rc), "page": page, "tail": tail}
    out = [json.dumps(hdr, ensure_ascii=False)]
    out += [json.dumps(e.to_json(), ensure_ascii=False) for e in events]
    out.append(json.dumps({"type": "footer", "skipped": {"huge": stats.huge, "hugeBytes": stats.huge_bytes, "unknown": dict(stats.unknown), "invalid": stats.invalid}, "page": page}))
    return out


def _page(lines_iter, out, enable: bool):
    if enable and getattr(out, "isatty", lambda: False)():
        lines = list(lines_iter)
        if len(lines) > shutil.get_terminal_size((100, 24)).lines:
            env = dict(os.environ)
            env.setdefault("LESS", "-RFX")
            pager = os.environ.get("PAGER") or "less"
            try:
                pr = subprocess.Popen([pager], stdin=subprocess.PIPE, env=env)
                try:
                    pr.stdin.write(("\n".join(lines) + "\n").encode())
                    pr.stdin.close()
                except BrokenPipeError:
                    pass
                pr.wait()
                return
            except OSError:
                pass
        for l in lines:
            print(l, file=out)
        return
    for l in lines_iter:
        print(l, file=out)


def run_logs(a, deps, out, err) -> int:
    deps = deps or C.Deps.default()
    info = C.collect_one(a.name, deps)
    if info is None:
        from ..cli import _unknown
        return _unknown(a.name, deps, err)
    src = resolve_source(info, deps)
    color = use_color(a.color, out)
    theme = Theme.detect(color, os.environ)
    width = shutil.get_terminal_size((100, 24)).columns if getattr(out, "isatty", lambda: False)() else 100
    flt = build_filter(a)
    stats = Stats()
    if src.kind == "screen":
        text = deps.tmux.capture(src.pane_id, history=2000) if src.pane_id else ""
        lines = [l.rstrip() for l in redact(text).splitlines()]
        if a.json:
            evs = [LogEvent(i, "", "meta", l, sub="screen") for i, l in enumerate(lines[-a.tail:])]
            for l in _lines_json(src, info, evs, 1, stats, a.tail):
                print(l, file=out)
            return 0
        print(render_header(src, info, theme), file=out)
        note = "no transcript; showing the tmux scrollback, not separated by sender" if src.pane_id else "no transcript found for this session"
        print(theme.p.dim(note), file=out)
        for l in lines[-a.tail:]:
            print(theme.p.dim(l), file=out)
        return 0
    size0 = os.path.getsize(src.path)
    if a.since or a.until:
        evs = list(forward_events(src.path, flt, stats))[-a.tail:]
    else:
        evs = page_events(src.path, a.tail, a.page, flt, stats)
    subs = subagents(src.path) if a.subagents or True else {}
    children = {}
    if a.subagents:
        for e in evs:
            if e.tool_id in subs:
                children[e.tool_id] = list(forward_events(subs[e.tool_id].path, Filter()))[:100]
    if a.json and not a.follow:
        for l in _lines_json(src, info, evs, a.page, stats, a.tail):
            print(l, file=out)
        return 0
    expand = {x for x in a.expand.split(",") if x}
    if a.json:
        print(json.dumps({"type": "header", "schemaVersion": SCHEMA_VERSION, "name": info.name, "source": src.kind, "page": a.page}), file=out)
        for e in evs:
            print(json.dumps(e.to_json(), ensure_ascii=False), file=out)
        out.flush()
    else:
        extra = f" · last {len(evs)} events" + (f" · page {a.page}" if a.page > 1 else "")
        body = render_events(evs, theme, width, a.tools, expand, a.tool_lines, a.search, subs, children)
        def gen():
            yield render_header(src, info, theme, extra)
            if a.page > 1 or len(evs) >= a.tail:
                yield theme.p.dim(f"page {a.page} · use --page {a.page + 1} for older")
            if stats.huge:
                yield theme.p.dim(f"[large record omitted: {stats.huge_bytes / 1048576:.1f} MB]")
            yield from body
        _page(gen(), out, enable=not (a.no_pager or a.follow))
    if not a.follow:
        return 0
    def resolver():
        i2 = C.collect_one(a.name, deps)
        if i2 is None or i2.claude is None:
            return None
        return resolve_source(i2, deps)
    try:
        for ev in follow(src, deps, size0, resolve=resolver, flt=flt):
            if a.json:
                print(json.dumps(ev.to_json() if isinstance(ev, LogEvent) else {"type": "marker", "text": ev.text}, ensure_ascii=False), file=out)
            else:
                for l in render_events([ev], theme, width, a.tools, expand, a.tool_lines, a.search, subs):
                    print(l, file=out)
            out.flush()
    except KeyboardInterrupt:
        pass
    return 0
