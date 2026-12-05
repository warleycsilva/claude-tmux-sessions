import json
import resource
import time

from tmux_sessions.logs.model import HugeLine
from tmux_sessions.logs.reader import iter_lines_reverse


def w(p, data):
    p.write_bytes(data)
    return p


def test_reverse_order(tmp_path):
    p = w(tmp_path / "a.jsonl", b"one\ntwo\nthree\n")
    assert list(iter_lines_reverse(p, block=4)) == [b"three", b"two", b"one"]


def test_partial_last_line_is_skipped(tmp_path):
    p = w(tmp_path / "a.jsonl", b"one\ntwo\nthr")
    assert list(iter_lines_reverse(p, block=3)) == [b"two", b"one"]


def test_empty_and_single(tmp_path):
    assert list(iter_lines_reverse(w(tmp_path / "e", b""))) == []
    assert list(iter_lines_reverse(w(tmp_path / "s", b"x\n"))) == [b"x"]


def test_huge_line_is_skipped_with_marker(tmp_path):
    p = w(tmp_path / "a.jsonl", b"one\n" + b"x" * 5000 + b"\ntwo\n")
    out = list(iter_lines_reverse(p, block=64, max_line=1000))
    assert out[0] == b"two" and isinstance(out[1], HugeLine) and out[1].size >= 5000 and out[2] == b"one"


def test_tail_200_on_100mb_under_1s_and_64mb(tmp_path):
    from tmux_sessions.logs.query import Filter, tail_events
    p = tmp_path / "big.jsonl"
    rec = json.dumps({"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"role": "user", "content": "hello " * 20}}).encode() + b"\n"
    noise = json.dumps({"type": "api-request", "x": "y" * 4000}).encode() + b"\n"
    with open(p, "wb") as f:
        chunk = (rec + noise * 10) * 100
        for _ in range(int(100 * 1024 * 1024 / len(chunk)) + 1):
            f.write(chunk)
        f.write(b"x" * (9 << 20) + b"\n")
        f.write(rec * 5)
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    t = time.time()
    ev = tail_events(p, 200, Filter())
    dt = time.time() - t
    grow_mb = (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before) / 1024
    assert len(ev) == 200 and dt < 1.0 and grow_mb < 64
