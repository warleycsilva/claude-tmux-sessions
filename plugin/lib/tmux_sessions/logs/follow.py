"""Follow a transcript as it grows (poll-based, partial-line safe)."""
from __future__ import annotations

import json
import os
import time
from typing import Callable, Iterator, Optional, Union

from .model import LogEvent, Marker, Stats
from .parse import ALLOWED_TYPES, parse_record, quick_type
from .query import Filter
from .source import LogSource


def _decode(line: bytes, seq: int) -> list[LogEvent]:
    qt = quick_type(line)
    if qt is not None and qt not in ALLOWED_TYPES:
        return []
    try:
        rec = json.loads(line)
    except ValueError:
        return []
    return parse_record(rec, seq) if isinstance(rec, dict) else []


def follow(src: LogSource, deps, start_offset: int, poll: float = 0.5, resolve_every: float = 5.0, clock=time,
           resolve: Optional[Callable[[], Optional[LogSource]]] = None, flt: Optional[Filter] = None,
           max_idle: Optional[float] = None) -> Iterator[Union[LogEvent, Marker]]:
    flt = flt or Filter()
    path = src.path
    offset = start_offset
    buf = b""
    try:
        ino = os.stat(path).st_ino
    except OSError:
        ino = None
    seq = 0
    last_resolve = clock.monotonic()
    started = clock.monotonic()
    while True:
        try:
            st = os.stat(path)
        except OSError:
            st = None
        if st is not None:
            if (ino is not None and st.st_ino != ino) or st.st_size < offset:
                ino, offset, buf = st.st_ino, 0, b""
                yield Marker("transcript restarted")
            if st.st_size > offset:
                with open(path, "rb") as f:
                    f.seek(offset)
                    data = f.read(st.st_size - offset)
                offset += len(data)
                buf += data
                *lines, buf = buf.split(b"\n")
                for line in lines:
                    for e in _decode(line, seq):
                        seq += 1
                        e.seq = seq
                        if flt.visible(e):
                            yield e
        if resolve is not None and clock.monotonic() - last_resolve >= resolve_every:
            last_resolve = clock.monotonic()
            new = resolve()
            if new is None:
                yield Marker("claude exited at " + time.strftime("%H:%M"))
                return
            if new.session_id != src.session_id and new.path:
                yield Marker(f"new conversation ({(new.session_id or '')[:8]})")
                src, path = new, new.path
                offset, buf = 0, b""
                try:
                    ino = os.stat(path).st_ino
                except OSError:
                    ino = None
        if max_idle is not None and clock.monotonic() - started > max_idle:
            return
        clock.sleep(poll)
