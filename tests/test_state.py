from pathlib import Path

from tmux_sessions.state import classify

S = Path(__file__).parent / "fixtures" / "screens"


def scr(n):
    return (S / f"{n}.txt").read_text()


def test_busy_registry():
    assert classify("busy", scr("idle"), "claude").state == "active"


def test_screen_busy_overrides_stale_idle():
    assert classify("idle", scr("busy"), "claude").state == "active"


def test_old_output_with_esc_to_interrupt_does_not_count():
    assert classify("idle", scr("old_interrupt"), "claude").state == "idle"


def test_rewind_dialog_name():
    s = classify("waiting", scr("rewind"), "claude")
    assert (s.state, s.detail) == ("waiting", "Rewind")


def test_permission_dialog():
    s = classify("waiting", scr("permission"), "claude")
    assert (s.state, s.detail) == ("waiting", "permission")


def test_idle_with_draft():
    s = classify("idle", scr("idle_draft"), "claude")
    assert (s.state, s.detail) == ("idle", "draft in prompt")


def test_idle_plain():
    assert classify("idle", scr("idle"), "claude") == classify("idle", scr("idle"), "claude")
    assert classify("idle", scr("idle"), "claude").detail is None


def test_zsh_pane_is_no_claude():
    s = classify(None, scr("zsh"), "zsh", has_claude=False)
    assert (s.state, s.detail) == ("no-claude", "zsh")
