import io
import json

from test_collect import world
from tmux_sessions.cli import main


def run(argv, deps):
    out, err = io.StringIO(), io.StringIO()
    rc = main(argv, deps=deps, out=out, err=err)
    return rc, out.getvalue(), err.getvalue()


def two(tmp_path):
    return world(tmp_path, [
        {"name": "demo-api", "pane_id": "%1", "status": "idle", "screen": "idle"},
        {"name": "demo-web", "pane_id": "%2", "status": "busy", "screen": "busy"},
        {"name": "docs-site", "pane_id": "%3", "status": "idle", "screen": "idle"}])


def test_exact_name_opens_detail(tmp_path):
    rc, out, _ = run(["demo-api", "--color", "never"], two(tmp_path))
    assert rc == 0 and "Worktree" in out and "Screen" in out


def test_substring_filters(tmp_path):
    rc, out, _ = run(["demo", "--color", "never"], two(tmp_path))
    assert rc == 0 and "demo-api" in out and "demo-web" in out and "docs-site" not in out


def test_unknown_name_exit_2_with_suggestions(tmp_path):
    rc, _, err = run(["show", "demo-apx"], two(tmp_path))
    assert rc == 2 and "not found" in err and "demo-api" in err


def test_json_contract_keys(tmp_path):
    d0 = two(tmp_path)
    rc, out, _ = run(["list", "--json"], d0)
    d = json.loads(out)
    s = d["sessions"][0]
    assert "generatedAt" in d
    for k in ("name", "createdAt", "activityAt", "attached", "pane", "claude", "state", "stateDetail", "summary", "runDir", "startScript", "taskFile", "statusFiles", "branch", "transcript"):
        assert k in s
    assert set(s["claude"]) >= {"pid", "sessionId", "name", "status", "statusUpdatedAt", "etimeSec", "rc"}
    rc, out, _ = run(["show", "demo-api", "--json"], d0)
    assert "screenTail" in json.loads(out)


def test_tmux_unavailable_exit_3(tmp_path):
    from tmux_sessions.tmux import TmuxUnavailable
    d = two(tmp_path)
    def boom(): raise TmuxUnavailable("x")
    d.tmux.list_sessions = boom
    assert run(["list"], d)[0] == 3
