import json

from logfix import *  # noqa
from tmux_sessions.logs import parse as P
from tmux_sessions.logs.model import Stats
from tmux_sessions.logs.query import Filter, mark_orphans, tail_events


def one(rec):
    return P.parse_record(rec, 0)


def test_user_string_and_text_blocks():
    assert one(user("hi"))[0].kind == "user"
    r = {"type": "user", "timestamp": "t", "message": {"content": [{"type": "text", "text": "blocks"}]}}
    assert one(r)[0].text == "blocks"


def test_assistant_groups_by_message_id(tmp_path):
    p = dump(tmp_path / "t.jsonl", [user("q"), assistant_text("a", "m1"), tool_use("Bash", {"command": "ls"}, "t1", "m1")])
    evs = tail_events(p, 10, Filter())
    assert [e.msg_id for e in evs if e.kind != "user"] == ["m1", "m1"]


def test_tool_call_summary_per_tool():
    s = P.tool_summary
    assert s("Bash", {"command": "git status\nsecond", "description": "d"}) == "git status  (d)"
    assert s("Read", {"file_path": "/x/y"}) == "/x/y"
    assert s("Grep", {"pattern": "foo", "path": "/p"}) == "foo  /p"
    assert s("Glob", {"pattern": "*.py"}) == "*.py"
    assert s("Agent", {"description": "do a thing"}) == "do a thing"
    assert s("Skill", {"skill": "x:y"}) == "x:y"
    assert s("WebFetch", {"url": "https://a.b/c?q=1"}) == "https://a.b/c"
    assert s("mcp__srv__tool", {}) == "srv · tool"
    assert s("Other", {"a": 1, "b": 2}) == "a, b"
    assert len(s("Bash", {"command": "x" * 300})) <= 100


def test_tool_result_error_flag():
    e = one(tool_result("t1", "boom", True))[0]
    assert e.kind == "tool_result" and e.is_error is True
    assert one(tool_result("t1", [{"type": "text", "text": "a"}, {"type": "tool_reference", "tool_name": "X"}]))[0].text.startswith("a")


def test_orphan_tool_result():
    evs = mark_orphans(one(tool_result("zz", "x")))
    assert evs[0].sub == "orphan"


def test_meta_hidden_by_default(tmp_path):
    p = dump(tmp_path / "t.jsonl", [user("<system-reminder>x</system-reminder>"), user("meta", isMeta=True), user("real")])
    assert [e.text for e in tail_events(p, 10, Filter())] == ["real"]
    assert len(tail_events(p, 10, Filter(meta=True))) == 3


def test_task_notification_is_system():
    e = one(user("<task-notification>\ndone\n</task-notification>"))[0]
    assert (e.kind, e.sub) == ("system", "notification")


def test_queued_command_is_user():
    r = {"type": "attachment", "timestamp": "t", "attachment": {"type": "queued_command", "prompt": "later"}}
    assert one(r)[0].kind == "user"
    assert one({"type": "attachment", "timestamp": "t", "attachment": {"type": "x"}})[0].kind == "meta"


def test_system_variants():
    assert one(system("turn_duration", durationMs=192000))[0].text == "⏱ turn 3m"
    assert one(system("compact_boundary"))[0].sub == "compaction"
    assert one(user("[Request interrupted by user]"))[0].sub == "interrupt"
    assert one({**user("summary"), "isCompactSummary": True})[0].sub == "compaction"


def test_pasted_content_collapsed():
    e = one(user("before <pasted_content id=x>a\nb\nc</pasted_content id=x> after"))[0]
    assert "[pasted: 3 lines]" in e.text


def test_thinking_hidden_by_default(tmp_path):
    p = dump(tmp_path / "t.jsonl", [assistant_thinking("hmm"), assistant_text("ok")])
    assert [e.kind for e in tail_events(p, 10, Filter())] == ["assistant"]
    assert [e.kind for e in tail_events(p, 10, Filter(thinking=True))] == ["thinking", "assistant"]


def test_noise_types_are_ignored_and_never_decoded(tmp_path, monkeypatch):
    noise = [{"type": t, "x": 1} for t in ("api-request", "api-request-blob", "session-owner", "bridge-session", "data-flow-records")]
    p = dump(tmp_path / "t.jsonl", noise + [user("real")])
    calls = []
    real = json.loads
    monkeypatch.setattr(json, "loads", lambda s, *a, **k: (calls.append(s), real(s, *a, **k))[1])
    evs = tail_events(p, 10, Filter())
    assert [e.text for e in evs] == ["real"] and len(calls) == 1


def test_unknown_type_counted_not_rendered(tmp_path):
    p = dump(tmp_path / "t.jsonl", [{"parentUuid": None, "type": "brand-new", "a": 1}, user("x")])
    st = Stats()
    assert len(tail_events(p, 10, Filter(), st)) == 1 and st.unknown["brand-new"] == 1


def test_malformed_line_and_partial(tmp_path):
    p = dump(tmp_path / "t.jsonl", [user("a"), b"{not json", user("b")], partial_tail=b'{"type":"user","mess')
    st = Stats()
    assert [e.text for e in tail_events(p, 10, Filter(), st)] == ["a", "b"] and st.invalid == 1
