import json
import os
import threading

from logfix import dump, user
from tmux_sessions.logs.follow import follow
from tmux_sessions.logs.model import LogEvent, Marker
from tmux_sessions.logs.source import LogSource


class Clock:
    def __init__(self, on_sleep=None):
        self.t = 0.0
        self.on_sleep = on_sleep or (lambda n: None)
        self.n = 0

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.t += s
        self.n += 1
        self.on_sleep(self.n)


def line(text):
    return (json.dumps(user(text)) + "\n").encode()


def run(p, clock, **kw):
    src = LogSource("transcript", p, "S1", None)
    return list(follow(src, None, os.path.getsize(p), clock=clock, max_idle=kw.pop("max_idle", 10), **kw))


def test_appends_are_streamed(tmp_path):
    p = dump(tmp_path / "a.jsonl", [user("old")])
    def on(n):
        if n == 2:
            open(p, "ab").write(line("new"))
    out = run(p, Clock(on))
    assert [e.text for e in out if isinstance(e, LogEvent)] == ["new"]


def test_partial_line_is_buffered(tmp_path):
    p = dump(tmp_path / "a.jsonl", [user("old")])
    full = line("complete")
    def on(n):
        if n == 2:
            open(p, "ab").write(full[:20])
        if n == 4:
            open(p, "ab").write(full[20:])
    out = run(p, Clock(on))
    assert [e.text for e in out] == ["complete"]


def test_truncation_reopens(tmp_path):
    p = dump(tmp_path / "a.jsonl", [user("old1"), user("old2")])
    def on(n):
        if n == 2:
            open(p, "wb").write(line("r"))
    out = run(p, Clock(on))
    assert any(isinstance(e, Marker) and "restarted" in e.text for e in out) and out[-1].text == "r"


def test_session_id_change_switches_file(tmp_path):
    a = dump(tmp_path / "a.jsonl", [user("old")])
    b = dump(tmp_path / "b.jsonl", [user("from the new one")])
    calls = []
    def resolve():
        calls.append(1)
        return LogSource("transcript", b, "S2", None)
    out = run(a, Clock(), resolve=resolve, resolve_every=1.0, max_idle=3)
    assert any(isinstance(e, Marker) and "new conversation" in e.text for e in out)
    assert any(isinstance(e, LogEvent) and e.text == "from the new one" for e in out)


def test_registry_gone_ends(tmp_path):
    p = dump(tmp_path / "a.jsonl", [user("old")])
    out = run(p, Clock(), resolve=lambda: None, resolve_every=1.0, max_idle=100)
    assert isinstance(out[-1], Marker) and "exited" in out[-1].text
