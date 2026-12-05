"""Line readers: reverse (bounded memory), forward (streaming)."""
from __future__ import annotations

import os
from typing import Iterator, Union

from .model import HugeLine


def _read_at(fd: int, n: int, offset: int) -> bytes:
    """Positional read without os.pread, which Windows does not have."""
    os.lseek(fd, offset, os.SEEK_SET)
    out = b""
    while len(out) < n:
        chunk = os.read(fd, n - len(out))
        if not chunk:
            break
        out += chunk
    return out


def iter_lines_reverse(path, block: int = 65536, max_line: int = 8 << 20) -> Iterator[Union[bytes, HugeLine]]:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        size = os.fstat(fd).st_size
        if size == 0:
            return
        last = _read_at(fd, 1, size - 1)
        drop_first = last != b"\n"
        pos = size
        carry: list[bytes] = []  # pieces in reverse file order
        carry_len = 0
        huge = False

        def finish(parts, length, was_huge):
            nonlocal drop_first
            if length == 0 and not was_huge:
                return None
            if drop_first:
                drop_first = False
                return None
            if was_huge:
                return HugeLine(length)
            return b"".join(reversed(parts))

        while pos > 0:
            n = min(block, pos)
            pos -= n
            data = _read_at(fd, n, pos)
            pieces = data.split(b"\n")
            # last piece joins the carry (its line continues into already-read bytes)
            tail = pieces[-1]
            if not huge:
                carry.append(tail)
                carry_len += len(tail)
                if carry_len > max_line:
                    huge = True
            else:
                carry_len += len(tail)
            if len(pieces) > 1:
                out = finish(carry, carry_len, huge)
                if out is not None:
                    yield out
                carry, carry_len, huge = [], 0, False
                for mid in reversed(pieces[1:-1]):
                    if mid:
                        if drop_first:
                            drop_first = False
                            continue
                        if len(mid) > max_line:
                            yield HugeLine(len(mid))
                        else:
                            yield mid
                head = pieces[0]
                carry = [head]
                carry_len = len(head)
                huge = carry_len > max_line
                if huge:
                    carry = []
        out = finish(carry, carry_len, huge)
        if out is not None:
            yield out
    finally:
        os.close(fd)


def iter_lines_forward(path, start: int = 0) -> Iterator[bytes]:
    with open(path, "rb") as f:
        if start:
            f.seek(start)
        for line in f:
            if line.endswith(b"\n"):
                yield line.rstrip(b"\n")
