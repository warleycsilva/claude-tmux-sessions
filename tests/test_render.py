import re

from tmux_sessions.model import ClaudeInfo, SessionInfo
from tmux_sessions.render import render_detail, render_table


def mk(name, state, detail=None, rc=True, summary="any summary"):
    return SessionInfo(name=name, created_at=0, activity_at=0, attached=False, pane=None,
                       claude=ClaudeInfo(1, "s", name, "idle", 0, 10, rc) if state != "no-claude" else None,
                       state=state, state_detail=detail, summary=summary, cwd="/a/b")


def sample():
    return [mk("a", "active"), mk("b", "waiting", "Rewind"), mk("c", "waiting", "Rewind"), mk("d", "waiting", "x"),
            mk("e", "idle", "draft in prompt")] + [mk(f"p{i}", "idle") for i in range(20)]


def test_table_has_counts_footer():
    t = render_table(sample(), False, 120, now=100)
    assert t.splitlines()[-1] == "25 sessions · 1 active · 3 waiting · 21 idle · 0 no claude"
    assert "waiting: Rewind" in t and "idle (draft)" in t and "●" in t


def test_no_color_has_no_ansi_and_color_has():
    assert "\x1b" not in render_table(sample(), False, 120, now=100)
    assert "\x1b[" in render_table(sample(), True, 120, now=100, env={})


def test_width_truncates_summary_only():
    s = [mk("long-name", "active", summary="x" * 200)]
    t = render_table(s, False, 60, now=100)
    row = t.splitlines()[1]
    assert len(row) <= 60 and row.endswith("…") and "long-name" in row


def test_detail_blocks():
    i = mk("a", "active"); i.screen_tail = ["line 1"]
    d = render_detail(i, False, 80, now=100)
    for blk in ("Summary", "State", "Time", "Remote Control", "Run directory", "Worktree", "Status files", "Transcript", "Screen"):
        assert blk in d
    assert "line 1" in d
