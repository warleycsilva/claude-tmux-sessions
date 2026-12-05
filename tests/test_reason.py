"""Why a session is active or waiting, queued prompts, duration and idle time."""
from pathlib import Path

import pytest

from conftest import FakeTmuxClient
from test_collect import world
from tmux_sessions import insights, transcript
from tmux_sessions.collect import collect, collect_one
from logfix import dump
from v02fix import NOW, call, core_deps, cost_state, msg, prompt, queue, result

BASH = msg("m1", blocks=[call("t1", "Bash", {"command": "sleep 1"})])


def one(monkeypatch, tmp_path, fields, recs):
    return collect(deps=core_deps(monkeypatch, tmp_path, [(101, fields, recs)]))[0]


def test_running_tool(monkeypatch, tmp_path):
    i = one(monkeypatch, tmp_path, {"status": "busy"}, [prompt("go"), BASH])
    assert i.reason == "running tool Bash" and i.pending_tools == ["Bash"] and i.reason_source == "registry+transcript"


def test_finished_tool_is_not_pending(monkeypatch, tmp_path):
    i = one(monkeypatch, tmp_path, {"status": "busy"}, [prompt("go"), BASH, result("t1")])
    assert i.reason == "working, no tool call pending" and i.pending_tools == []


def test_interrupted_turn_clears_pending(monkeypatch, tmp_path):
    i = one(monkeypatch, tmp_path, {"status": "busy"}, [BASH, prompt("[Request interrupted by user]")])
    assert i.pending_tools == []


def test_running_subagent(monkeypatch, tmp_path):
    i = one(monkeypatch, tmp_path, {"status": "busy"}, [msg("m", blocks=[call("a", "Agent", {"description": "d"})])])
    assert i.reason == "running subagent"


def test_waiting_with_pending_tool_never_claims_permission(monkeypatch, tmp_path):
    i = one(monkeypatch, tmp_path, {"status": "waiting"}, [BASH])
    assert i.state == "waiting" and i.reason == "unknown" and "permission" not in i.reason


def test_registry_waiting_values_are_attributed(monkeypatch, tmp_path):
    i = one(monkeypatch, tmp_path, {"status": "waiting", "waitingFor": "permission prompt"}, [BASH])
    assert i.reason == "permission prompt (reported by registry)" and i.reason_source == "registry"
    assert "screen" not in i.reason


def test_unlisted_registry_value_is_unknown(monkeypatch, tmp_path):
    i = one(monkeypatch, tmp_path, {"status": "waiting", "waitingFor": "something new"}, None)
    assert i.reason == "unknown"


def test_question_tool(monkeypatch, tmp_path):
    i = one(monkeypatch, tmp_path, {"status": "waiting"}, [msg("m", blocks=[call("q", "AskUserQuestion", {})])])
    assert i.reason == "question waiting for your answer"


@pytest.mark.parametrize("screen,expected", [("permission", "permission prompt on screen"), ("rewind", "dialog on screen: Rewind")])
def test_screen_reason_only_from_screen(tmp_path, screen, expected):
    d = world(tmp_path, [{"name": "s", "pane_id": "%1", "status": "waiting", "screen": screen}])
    i = collect(deps=d)[0]
    assert (i.reason, i.reason_source) == (expected, "screen")


def test_busy_tmux_screen_without_dialog(tmp_path):
    d = world(tmp_path, [{"name": "s", "pane_id": "%1", "status": "waiting", "screen": "idle"}])
    assert collect(deps=d)[0].reason == "unknown"


def test_idle_and_draft_reasons(tmp_path):
    d = world(tmp_path, [{"name": "a", "pane_id": "%1", "status": "idle", "screen": "idle"},
                         {"name": "b", "pane_id": "%2", "status": "idle", "screen": "idle_draft"},
                         {"name": "c", "pane_id": "%3", "status": None, "screen": "zsh", "claude": False}])
    r = {i.name: i.reason for i in collect(deps=d)}
    assert r == {"a": "waiting for input", "b": "waiting for input (unsent draft on screen)", "c": "no Claude process"}


def test_queue_counts_prompts_but_not_notifications(tmp_path):
    p = dump(tmp_path / "s.jsonl", [queue("enqueue", "first"), queue("enqueue", "<task-notification></task-notification>"),
                                    queue("enqueue", "second"), queue("dequeue")])
    assert transcript.scan(p).queued_prompts() == 1


def test_queue_remove_by_content_and_reset_on_exit(tmp_path):
    p = dump(tmp_path / "s.jsonl", [queue("enqueue", "a"), queue("enqueue", "b"), queue("remove", "b")])
    assert [q[1] for q in transcript.scan(p).queue] == ["a"]
    p = dump(tmp_path / "t.jsonl", [queue("enqueue", "a"), cost_state(1.0, {})])
    assert transcript.scan(p).queued_prompts() == 0


def test_queued_prompts_field_has_count_not_text(monkeypatch, tmp_path):
    i = one(monkeypatch, tmp_path, {}, [queue("enqueue", "private words")])
    assert i.queued_prompts == 1 and i.reason == "idle with 1 queued prompt" and "private" not in repr(i.reason)


def test_duration_and_idle(monkeypatch, tmp_path):
    i = one(monkeypatch, tmp_path, {}, None)
    assert (i.duration_sec, i.duration_source, i.idle_sec) == (3600, "registry", 600)


def test_busy_session_has_no_idle_time(monkeypatch, tmp_path):
    assert one(monkeypatch, tmp_path, {"status": "busy"}, None).idle_sec is None


def test_duration_falls_back_to_process_then_cost_state(monkeypatch, tmp_path):
    i = one(monkeypatch, tmp_path, {"startedAt": None}, None)
    assert i.duration_source == "process" and i.duration_sec == 3605
    from tmux_sessions import procs
    d = core_deps(monkeypatch, tmp_path / "b", [(101, {"startedAt": None}, [cost_state(1.0, {})])])
    monkeypatch.setattr(procs, "etime_seconds", lambda pid: None)
    i = collect(deps=d)[0]
    assert (i.duration_sec, i.duration_source) == (90, "cost-state")


def test_reason_unknown_state():
    assert insights.reason("unknown", None, None, None, None, False, [], 0) == ("unknown", "none")
