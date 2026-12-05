"""Tail / page / forward queries over a transcript, with filters applied before counting."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Iterator, Optional

from .model import HugeLine, LogEvent, Stats
from .parse import ALLOWED_TYPES, parse_record, quick_type
from .reader import iter_lines_forward, iter_lines_reverse

BASE_KINDS = {"user", "assistant", "system", "tool_call", "tool_result"}


@dataclass
class Filter:
    kinds: set = field(default_factory=lambda: set(BASE_KINDS))
    tools_mode: str = "collapsed"
    thinking: bool = False
    meta: bool = False
    everything: bool = False
    search: Optional[str] = None
    errors_only: bool = False
    since: Optional[datetime] = None
    until: Optional[datetime] = None

    def visible(self, ev: LogEvent) -> bool:
        k = ev.kind
        if k == "thinking":
            return self.thinking or self.everything
        if k == "meta":
            if ev.sub in ("attachment", "hidden-system"):
                return self.everything
            return self.meta or self.everything
        if k in ("tool_call", "tool_result"):
            if self.tools_mode == "hidden" and not self.errors_only:
                return False
        if k not in self.kinds and not (self.everything and k in BASE_KINDS):
            return False
        if self.errors_only and not (k == "tool_result" and ev.is_error):
            return False
        if self.search and self.search.lower() not in (ev.text or "").lower():
            return False
        if (self.since or self.until) and ev.ts:
            t = parse_ts(ev.ts)
            if t and ((self.since and t < self.since) or (self.until and t > self.until)):
                return False
        return True


def parse_ts(ts: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _decode(line: bytes, seq: int, stats: Stats) -> list[LogEvent]:
    qt = quick_type(line)
    if qt is not None and qt not in ALLOWED_TYPES:
        return []  # noise: never decoded
    try:
        rec = json.loads(line)
    except ValueError:
        stats.invalid += 1
        return []
    if not isinstance(rec, dict):
        return []
    t = rec.get("type")
    if t not in ALLOWED_TYPES:
        stats.unknown[str(t)] += 1
        return []
    return parse_record(rec, seq)


def mark_orphans(events: list[LogEvent]) -> list[LogEvent]:
    calls = {e.tool_id for e in events if e.kind == "tool_call"}
    for e in events:
        if e.kind == "tool_result" and e.tool_id not in calls:
            e.sub = "orphan"
    return events


def tail_events(path, n: int, flt: Filter, stats: Optional[Stats] = None) -> list[LogEvent]:
    stats = stats or Stats()
    got: list[LogEvent] = []  # reverse chronological, visible only
    seq = 0
    err_ids: set = set()
    oldest_msg: Optional[str] = None
    for line in iter_lines_reverse(path):
        seq += 1
        if isinstance(line, HugeLine):
            stats.huge += 1
            stats.huge_bytes += line.size
            continue
        evs = _decode(line, -seq, stats)
        if len(got) >= n:
            # close the current message-id group, then stop
            if not (oldest_msg and any(e.msg_id == oldest_msg for e in evs)):
                break
        for e in reversed(evs):
            if flt.errors_only and e.kind == "tool_call":
                continue
            if flt.visible(e):
                got.append(e)
                if e.kind in ("assistant", "tool_call", "thinking") and e.msg_id:
                    oldest_msg = e.msg_id
                else:
                    oldest_msg = None
                if e.kind == "tool_result" and e.is_error and e.tool_id:
                    err_ids.add(e.tool_id)
    got.reverse()
    for i, e in enumerate(got):
        e.seq = i
    if flt.errors_only:
        # re-attach the matching tool calls (best effort, those inside the window)
        return mark_orphans(got)
    return mark_orphans(got)


def page_events(path, n: int, page: int, flt: Filter, stats: Optional[Stats] = None) -> list[LogEvent]:
    evs = tail_events(path, n * max(1, page), flt, stats)
    end = max(0, len(evs) - (max(1, page) - 1) * n)
    return evs[:end]


def forward_events(path, flt: Filter, stats: Optional[Stats] = None, start: int = 0) -> Iterator[LogEvent]:
    stats = stats or Stats()
    seq = 0
    for line in iter_lines_forward(path, start):
        if len(line) > (8 << 20):
            stats.huge += 1
            stats.huge_bytes += len(line)
            continue
        for e in _decode(line, seq, stats):
            seq += 1
            e.seq = seq
            if flt.visible(e):
                yield e
