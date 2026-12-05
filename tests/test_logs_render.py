from logfix import *  # noqa
from tmux_sessions.logs.model import LogEvent
from tmux_sessions.logs.parse import parse_record
from tmux_sessions.logs.render import Theme, render_events


def evs():
    recs = [user("hi everyone", 1), assistant_text("sure", "m1", 2), tool_use("Bash", {"command": "ls -la", "description": "list"}, "toolidabc123", "m1", 3),
            tool_result("toolidabc123", "a\nb\nc\nd", None, 4), tool_use("Bash", {"command": "fail"}, "toolid999999", "m2", 5), tool_result("toolid999999", "x\ny", True, 6),
            system("turn_duration", 7, durationMs=192000)]
    out = []
    for i, r in enumerate(recs):
        out += parse_record(r, i)
    return out


def render(color, env=None, **kw):
    t = Theme.detect(color, env or {})
    return "\n".join(render_events(evs(), t, 80, **kw))


def test_labels_without_color():
    r = render(False)
    assert "[YOU]" in r and "[CLAUDE]" in r and "[SYSTEM]" in r and "\x1b" not in r


def test_no_color_env():
    from tmux_sessions.ansi import use_color
    import io
    assert use_color("always", io.StringIO(), {"NO_COLOR": "1"}) is False


def test_truecolor_vs_256():
    assert "38;2;" in render(True, {"COLORTERM": "truecolor"})
    r = render(True, {})
    assert "38;5;" in r and "38;2;" not in r


def test_distinct_colors_per_sender():
    r = render(True, {"COLORTERM": "truecolor"})
    assert "0;114;178" in r  # user blue bg
    assert "0;158;115" in r  # assistant green
    assert "230;159;0" in r  # system orange


def test_tools_collapsed_one_line_with_index():
    r = render(False)
    assert "⚙ Bash  ls -la" in r and "[abc123]" in r and "↳ ok · 4 lines" in r
    assert "    b" not in r


def test_expand_single_tool():
    r = render(False, expand={"abc123"})
    assert '"command": "ls -la"' in r and "    b" in r.replace("           b", "    b")


def test_tool_lines_limit():
    r = render(False, tools="expanded", tool_lines=2)
    assert "… +" in r


def test_error_result_label():
    assert "↳ error · 2 lines" in render(False)


def test_tools_hidden():
    r = render(False, tools="hidden")
    assert "⚙" not in r and "↳" not in r


def test_orphan_result():
    e = LogEvent(0, "", "tool_result", "x", tool_id="abcdefzzz", sub="orphan", extra_lines=1)
    out = "\n".join(render_events([e], Theme.detect(False, {}), 80))
    assert "result of an earlier call (efzzz" in out or "result of an earlier call (" in out
