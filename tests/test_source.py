import json
from pathlib import Path

from logfix import dump, user
from tmux_sessions.collect import Deps
from tmux_sessions.logs.source import find_by_title, resolve_source, slug, subagents
from tmux_sessions.model import ClaudeInfo, PaneInfo, SessionInfo


def info(cwd="/home/user/projects/demo", sid="S1", name="alpha"):
    return SessionInfo(name=name, created_at=0, activity_at=0, attached=False, pane=PaneInfo("%1", 1, cwd, "claude"),
                       claude=ClaudeInfo(1, sid, name, "idle", 0, 1, False) if sid else None, state="idle", state_detail=None, summary="s", cwd=cwd)


def deps(tmp_path):
    return Deps(claude_home=tmp_path / "home", tmux=None, proc=tmp_path / "proc", roots=[])


def title(t):
    return {"type": "custom-title", "customTitle": t, "sessionId": "x"}


def test_slug_matches_claude_rule():
    assert slug("/home/user/projects/a.b_c") == "-home-user-projects-a-b-c"


def test_resolves_by_registry_session_id(tmp_path):
    pdir = tmp_path / "home" / "projects" / slug("/home/user/projects/demo")
    pdir.mkdir(parents=True)
    dump(pdir / "S1.jsonl", [user("x")])
    s = resolve_source(info(), deps(tmp_path))
    assert s.kind == "transcript" and s.path.name == "S1.jsonl"


def test_falls_back_to_custom_title(tmp_path):
    pdir = tmp_path / "home" / "projects" / slug("/home/user/projects/demo")
    pdir.mkdir(parents=True)
    dump(pdir / "old.jsonl", [title("alpha"), user("x")])
    dump(pdir / "other.jsonl", [title("beta")])
    s = resolve_source(info(sid="GONE"), deps(tmp_path))
    assert s.kind == "transcript-by-title" and s.path.name == "old.jsonl"


def test_multiple_jsonl_requires_title_match(tmp_path):
    pdir = tmp_path / "p"
    pdir.mkdir()
    dump(pdir / "a.jsonl", [title("x")])
    dump(pdir / "b.jsonl", [title("y")])
    assert find_by_title(pdir, {"zzz"}) is None
    assert find_by_title(pdir, {"y"}).name == "b.jsonl"


def test_screen_fallback_when_no_transcript(tmp_path):
    (tmp_path / "home").mkdir()
    assert resolve_source(info(sid=None), deps(tmp_path)).kind == "screen"


def test_subagents_indexed_by_tool_use_id(tmp_path):
    t = dump(tmp_path / "S1.jsonl", [user("x")])
    d = tmp_path / "S1" / "subagents"
    d.mkdir(parents=True)
    dump(d / "agent-a1.jsonl", [user("sub")])
    (d / "agent-a1.meta.json").write_text(json.dumps({"toolUseId": "tu1", "description": "do x", "agentType": "general"}))
    r = subagents(t)
    assert r["tu1"].description == "do x" and r["tu1"].path.name == "agent-a1.jsonl"
