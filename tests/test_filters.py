from logfix import *  # noqa
from tmux_sessions.logs.query import Filter, page_events, tail_events, forward_events


def conv(tmp_path, n=10):
    recs = []
    for k in range(n):
        recs += [user(f"question {k}"), assistant_text(f"answer {k}", f"m{k}"), tool_use("Bash", {"command": f"cmd{k}"}, f"id{k:04d}xx", f"m{k}"), tool_result(f"id{k:04d}xx", "ok", k == 3)]
    return dump(tmp_path / "c.jsonl", recs)


def test_only_user(tmp_path):
    evs = tail_events(conv(tmp_path), 100, Filter(kinds={"user"}))
    assert len(evs) == 10 and all(e.kind == "user" for e in evs)


def test_tail_counts_visible_events(tmp_path):
    evs = tail_events(conv(tmp_path), 3, Filter(kinds={"user"}))
    assert [e.text for e in evs] == ["question 7", "question 8", "question 9"]


def test_tail_closes_message_group(tmp_path):
    evs = tail_events(conv(tmp_path), 2, Filter())
    # last 2 visible = tool_call + tool_result? group of m9 (text+call) must be whole
    ids = [e.msg_id for e in evs if e.msg_id]
    assert "m9" in ids and [e.kind for e in evs if e.msg_id == "m9"] == ["assistant", "tool_call"]


def test_page_2(tmp_path):
    p = conv(tmp_path)
    f = Filter(kinds={"user"})
    assert [e.text for e in page_events(p, 3, 1, f)] == ["question 7", "question 8", "question 9"]
    assert [e.text for e in page_events(p, 3, 2, f)] == ["question 4", "question 5", "question 6"]


def test_search_highlight_filter(tmp_path):
    evs = tail_events(conv(tmp_path), 50, Filter(search="ANSWER 5"))
    assert [e.text for e in evs] == ["answer 5"]


def test_errors_shortcut(tmp_path):
    evs = tail_events(conv(tmp_path), 50, Filter(errors_only=True))
    assert len(evs) == 1 and evs[0].is_error


def test_tools_hidden(tmp_path):
    assert not [e for e in tail_events(conv(tmp_path), 100, Filter(tools_mode="hidden")) if e.kind.startswith("tool")]


def test_forward_since(tmp_path):
    from datetime import datetime, timezone
    p = dump(tmp_path / "f.jsonl", [user("a", 1), user("b", 30), user("c", 50)])
    evs = list(forward_events(p, Filter(since=datetime(2026, 1, 1, 14, 2, 20, tzinfo=timezone.utc))))
    assert [e.text for e in evs] == ["b", "c"]
