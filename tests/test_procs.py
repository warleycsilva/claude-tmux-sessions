from conftest import make_proc
from tmux_sessions.procs import cmdline, find_claude_descendant, has_remote_control


def test_rc_true_for_flag():
    assert has_remote_control(["claude", "--name", "x", "--remote-control", "x", "--", "prompt"])


def test_rc_ignores_tokens_after_double_dash():
    assert not has_remote_control(["claude", "--name", "x", "--", "text with --remote-control"])
    assert not has_remote_control(["claude", "--", "--remote-control"])


def test_rc_prefix_flag_alone_is_false():
    assert not has_remote_control(["claude", "--remote-control-session-name-prefix", "p"])


def test_rc_equals_form():
    assert has_remote_control(["claude", "--remote-control=abc"])


def test_find_claude_descendant(tmp_path):
    proc = make_proc(tmp_path, {1: (0, 1, ["init"]), 100: (1, 2, ["zsh"]), 101: (100, 3, ["bash", "start.sh"]), 102: (101, 4, ["/usr/bin/claude", "--name", "n"])})
    assert find_claude_descendant(100, proc) == 102
    assert find_claude_descendant(101, proc) == 102
    assert find_claude_descendant(102, proc) == 102


def test_cmdline_tokenized(tmp_path):
    proc = make_proc(tmp_path, {5: (1, 1, ["claude", "a b", "--"])})
    assert cmdline(5, proc) == ["claude", "a b", "--"]
