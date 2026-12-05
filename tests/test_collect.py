import json
from pathlib import Path

from conftest import FakeTmuxClient, make_proc
from tmux_sessions.collect import Deps, collect, collect_one, match_filter
from tmux_sessions.tmux import TmuxPane, TmuxSession

S = Path(__file__).parent / "fixtures" / "screens"


def scr(n):
    return (S / f"{n}.txt").read_text()


def pane(sess, pid, pid_cmd="claude", pid_id=None, path="/home/user/projects/demo"):
    return TmuxPane(sess, 0, True, True, pid_id, pid, pid_cmd, path, "", "/", False)


def world(tmp_path, specs):
    """specs: list of dict(name, pane_id, status, screen, claude=True, argv, activity, via='tmux'|'tree')."""
    procs, sess, panes, screens = {}, [], [], {}
    reg = tmp_path / "home" / "sessions"
    reg.mkdir(parents=True)
    for i, sp in enumerate(specs):
        cpid = 1000 + i * 10
        sess.append(TmuxSession(sp["name"], 100, sp.get("activity", 200), False, 1))
        pid_pane = cpid - 1 if sp.get("via") == "tree" else cpid
        panes.append(pane(sp["name"], pid_pane, sp.get("cmd", "claude" if sp.get("claude", True) else "zsh"), sp["pane_id"]))
        screens[sp["pane_id"]] = scr(sp["screen"])
        if sp.get("via") == "tree":
            procs[pid_pane] = (1, 1, ["zsh"])
        if sp.get("claude", True):
            procs[cpid] = (pid_pane if sp.get("via") == "tree" else 1, 50 + i, sp.get("argv", ["claude", "--remote-control", "x", "--", "p"]))
            (reg / f"{cpid}.json").write_text(json.dumps({
                "pid": cpid, "sessionId": f"sid{i}", "cwd": "/home/user/projects/demo", "name": sp["name"], "status": sp["status"],
                "statusUpdatedAt": sp.get("activity", 200) * 1000, "procStart": str(50 + i),
                "tmux": f"{sp['name']}:@1.{sp['pane_id']}"}))
        else:
            procs[pid_pane] = (1, 1, ["zsh"])
    proc = make_proc(tmp_path / "proc", procs)
    deps = Deps(tmux=FakeTmuxClient(sess, panes, screens), claude_home=tmp_path / "home", proc=proc, roots=[], etime=lambda p: 120, branch=lambda c: "main")
    return deps


def test_pane_without_claude(tmp_path):
    d = world(tmp_path, [{"name": "dead", "pane_id": "%1", "status": None, "screen": "zsh", "claude": False}])
    i = collect(deps=d)[0]
    assert (i.state, i.state_detail) == ("no-claude", "zsh") and i.claude is None


def test_order_active_first(tmp_path):
    d = world(tmp_path, [
        {"name": "a-idle", "pane_id": "%1", "status": "idle", "screen": "idle", "activity": 500},
        {"name": "b-busy", "pane_id": "%2", "status": "busy", "screen": "busy", "activity": 100},
        {"name": "c-dlg", "pane_id": "%3", "status": "waiting", "screen": "rewind"},
        {"name": "d-dead", "pane_id": "%4", "status": None, "screen": "zsh", "claude": False},
    ])
    assert [i.name for i in collect(deps=d)] == ["b-busy", "c-dlg", "a-idle", "d-dead"]


def test_screen_tail_is_redacted(tmp_path):
    d = world(tmp_path, [{"name": "s", "pane_id": "%1", "status": "idle", "screen": "idle"}])
    d.tmux._screens["%1"] = "ok\nPGPASSWORD=" + "abc12345" + " psql\n"
    i = collect_one("s", d)
    assert "abc12345" not in "\n".join(i.screen_tail) and i.screen_tail


def test_old_sessions_map_through_registry_tmux_field(tmp_path):
    # pane pid is a zsh; claude is a grandchild; registry maps by pane id
    d = world(tmp_path, [{"name": "old", "pane_id": "%7", "status": "idle", "screen": "idle", "via": "tree", "cmd": "zsh"}])
    i = collect(deps=d)[0]
    assert i.claude and i.state == "idle" and i.claude.rc


def test_rc_false_when_only_in_prompt(tmp_path):
    d = world(tmp_path, [{"name": "n", "pane_id": "%1", "status": "idle", "screen": "idle", "argv": ["claude", "--", "use --remote-control"]}])
    assert collect(deps=d)[0].claude.rc is False


def test_match_filter():
    assert match_filter("demo-v3", "DEMO") and match_filter("demo-v3", "demo-*3") and not match_filter("x", "demo")


def test_collect_one_missing(tmp_path):
    d = world(tmp_path, [{"name": "s", "pane_id": "%1", "status": "idle", "screen": "idle"}])
    assert collect_one("zzz", d) is None


def test_two_registry_entries_on_same_pane_prefers_interactive(tmp_path):
    d = world(tmp_path, [{"name": "s", "pane_id": "%1", "status": "idle", "screen": "idle", "via": "tree", "cmd": "zsh"}])
    # a later `claude -p` child (deeper, no RC) inherits the same pane
    make_proc(d.proc, {5000: (1000, 99, ["claude", "-p", "x"])})
    (d.claude_home / "sessions" / "5000.json").write_text(json.dumps({"pid": 5000, "sessionId": "p", "cwd": "/home/user/projects/demo", "status": "busy", "procStart": "99", "tmux": "s:@1.%1"}))
    i = collect(deps=d)[0]
    assert i.claude.pid == 1000 and i.claude.rc is True
