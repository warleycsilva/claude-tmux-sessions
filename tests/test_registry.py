import json
import builtins
from pathlib import Path

from conftest import make_proc
from tmux_sessions.registry import load_registry, pane_id_of


def test_pane_id_of():
    assert pane_id_of("docs-site:@5.%5") == "%5"
    assert pane_id_of(None) is None
    assert pane_id_of("x") is None


def _home(tmp_path, entries):
    s = tmp_path / "home" / "sessions"
    s.mkdir(parents=True)
    for pid, d in entries.items():
        (s / f"{pid}.json").write_text(json.dumps(d))
    (s / "123.abcdef.key").write_text("FAKE-KEY-DO-NOT-READ")
    return tmp_path / "home"


def test_key_files_are_never_opened(tmp_path, monkeypatch):
    proc = make_proc(tmp_path / "proc", {10: (1, 555, ["claude"])})
    home = _home(tmp_path, {10: {"pid": 10, "sessionId": "s", "cwd": "/x", "procStart": "555", "tmux": "a:@1.%1"}})
    opened = []
    real = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (opened.append(str(self)), real(self, *a, **k))[1])
    real_open = builtins.open
    monkeypatch.setattr(builtins, "open", lambda f, *a, **k: (opened.append(str(f)), real_open(f, *a, **k))[1])
    r = load_registry(home, proc)
    assert len(r) == 1 and r[0].tmux_target == "a:@1.%1"
    assert not any(p.endswith(".key") for p in opened)


def test_pid_reuse_is_ignored(tmp_path):
    proc = make_proc(tmp_path / "proc", {10: (1, 999, ["other"])})
    home = _home(tmp_path, {10: {"pid": 10, "sessionId": "s", "cwd": "/x", "procStart": "555"}})
    assert load_registry(home, proc) == []


def test_dead_pid_and_invalid_json_ignored(tmp_path):
    proc = make_proc(tmp_path / "proc", {10: (1, 5, ["claude"])})
    home = _home(tmp_path, {11: {"pid": 11, "sessionId": "s", "cwd": "/x"}})
    (home / "sessions" / "12.json").write_text("{not json")
    assert load_registry(home, proc) == []
