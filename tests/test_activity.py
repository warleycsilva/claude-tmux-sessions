"""Subagent count and state, files touched, branch, JSON contract and text output."""
import io
import json
import os

import pytest

from logfix import dump
from test_collect import world
from tmux_sessions import insights, transcript
from tmux_sessions.cli import main
from tmux_sessions.collect import collect
from tmux_sessions.render import render_detail, render_table
from v02fix import NOW, call, child, core_deps, cost_state, msg, prompt, queue, result, usage

LAUNCH = {"status": "async_launched", "isAsync": True, "agentId": "bg"}
RECS = [
    msg("m1", blocks=[call("t-ok", "Agent", {"description": "first"}), call("t-bg", "Task", {"description": "second"}),
                      call("t-bad", "Agent", {"description": "third"}), call("t-now", "Agent", {"description": "fourth"})]),
    result("t-ok", {"status": "completed", "agentId": "ok"}),
    result("t-bg", LAUNCH),
    result("t-bad", error=True),
]


def agents(tmp_path, recs, files=(), alive=True, age=0):
    p = dump(tmp_path / "s.jsonl", recs)
    for aid, tid in files:
        f = child(p, aid, [msg("c-" + aid, usage(5, 5))], tool_id=tid)
        os.utime(f, (NOW - age, NOW - age))
    s = transcript.scan(p)
    a = insights.subagents(s, transcript.subagent_files(p, s.messages), alive, NOW)
    return a, {i["description"]: i["state"] for i in a["items"]}


def test_states_from_calls_files_and_results(tmp_path):
    a, st = agents(tmp_path, RECS, [("ok", "t-ok"), ("bg", "t-bg"), ("now", "t-now")])
    assert st == {"first": "completed", "second": "running", "third": "failed", "fourth": "running"}
    assert (a["total"], a["running"], a["completed"], a["failed"]) == (4, 2, 1, 1)


def test_call_without_a_child_transcript_is_not_claimed_running(tmp_path):
    _a, st = agents(tmp_path, RECS)
    assert st["fourth"] == "unknown"


def test_quiet_background_agent_stays_launched(tmp_path):
    a, st = agents(tmp_path, RECS, [("bg", "t-bg")], age=3600)
    assert st["second"] == "async_launched" and a["asyncLaunched"] == 1


def test_nothing_runs_without_a_process(tmp_path):
    a, st = agents(tmp_path, RECS, [("bg", "t-bg")], alive=False)
    assert a["running"] == 0 and st["fourth"] == "unknown" and st["second"] == "async_launched"


@pytest.mark.parametrize("record", [
    prompt("<task-notification>\n<task-id>bg</task-id>\n<status>completed</status>\n</task-notification>"),
    queue("enqueue", "<task-notification><tool-use-id>t-bg</tool-use-id><status>completed</status></task-notification>"),
])
def test_completion_notice_finishes_background_agent(tmp_path, record):
    _a, st = agents(tmp_path, RECS + [record], [("bg", "t-bg")])
    assert st["second"] == "completed"


def test_child_without_a_call_is_counted(tmp_path):
    a, _ = agents(tmp_path, [prompt("x")], [("lone", None)], age=3600)
    assert a["total"] == 1 and a["unknown"] == 1


def test_files_are_names_only_short_and_redacted(monkeypatch, tmp_path):
    secret = "ghp_" + "a1B2" * 9
    blocks = [call(f"r{n}", "Read", {"file_path": f"/home/user/project/src/f{n}.py"}) for n in range(10)]
    blocks += [call("e", "Edit", {"file_path": "/home/user/project/src/f0.py"}),
               call("w", "Write", {"file_path": f"/home/user/project/{secret}"}),
               call("g", "Grep", {"pattern": "x", "path": "/home/user/project/src"}),
               call("g2", "Grep", {"pattern": "x", "path": "/home/user/project/notes.md"}),
               call("gl", "Glob", {"pattern": "**/*.py"}),
               call("b", "Bash", {"command": "cat /home/user/project/other.txt"})]
    i = collect(deps=core_deps(monkeypatch, tmp_path, [(101, {}, [msg("m", blocks=blocks)])]))[0]
    assert len(i.files) == 8 and i.files_total == 12
    assert i.files[0] == "notes.md" and "f0.py" in i.files and "src" not in i.files and "other.txt" not in i.files
    assert secret not in json.dumps(i.files) and not any("/" in f for f in i.files)


def test_live_branch_wins_over_transcript(monkeypatch, tmp_path):
    recs = [msg("m", gitBranch="old-branch")]
    i = collect(deps=core_deps(monkeypatch, tmp_path, [(101, {}, recs)], branch="live"))[0]
    assert (i.branch, i.branch_source) == ("live", "git")
    i = collect(deps=core_deps(monkeypatch, tmp_path / "b", [(101, {}, recs)]))[0]
    assert (i.branch, i.branch_source) == ("old-branch", "transcript")


NEW = ("reason", "reasonSource", "pendingTools", "queuedPrompts", "durationSec", "durationSource", "idleSec",
       "cost", "context", "subagents", "branchSource", "files", "filesTotal", "source")


def test_json_is_versioned_and_only_adds_fields(monkeypatch, tmp_path):
    d = core_deps(monkeypatch, tmp_path, [(101, {"messagingSocketPath": "/tmp/demo.sock"}, RECS + [cost_state(1.0, {})])])
    for argv in (["list", "--json"], ["show", "demo-101", "--json"], ["logs", "demo-101", "--json"]):
        out = io.StringIO()
        assert main(argv, deps=d, out=out, err=io.StringIO()) == 0
        doc = json.loads(out.getvalue().splitlines()[0])
        assert doc["schemaVersion"] == 1 and "demo.sock" not in out.getvalue()
        if argv[0] != "logs":
            session = doc["sessions"][0] if argv[0] == "list" else doc
            assert all(k in session for k in NEW)
            assert "rcKnown" in session["claude"] and session["context"] is None or session["context"]["approximate"]


def test_table_and_detail_label_estimates_and_approximation(monkeypatch, tmp_path):
    d = core_deps(monkeypatch, tmp_path, [(101, {"status": "busy"}, [msg("m", usage(1000, 1000, 400_000))])])
    i = collect(deps=d)[0]
    table = render_table([i], False, 160, now=NOW)
    assert "WHY" in table and "COST" in table and "CTX" in table and "~$" in table and "~40%" in table
    narrow = render_table([i], False, 60, now=NOW)
    assert all(len(l) <= 60 for l in narrow.splitlines()[1:-1])
    detail = render_detail(i, False, 100, now=NOW)
    assert "Context (approximate)" in detail and "(approximate)" in detail and "(estimated)" in detail and "idle:" not in detail


def test_tmux_sessions_keep_registry_sessions_outside_panes(tmp_path):
    d = world(tmp_path, [{"name": "s", "pane_id": "%1", "status": "idle", "screen": "idle"}])
    from conftest import make_proc
    make_proc(d.proc, {7000: (1, 9, ["claude"])})
    (d.claude_home / "sessions" / "7000.json").write_text(json.dumps({"pid": 7000, "sessionId": "z", "cwd": "/home/user/project", "name": "s", "status": "busy", "procStart": "9"}))
    infos = collect(deps=d)
    assert sorted((i.source, i.name) for i in infos) == [("registry", "s-z"), ("tmux", "s")]
