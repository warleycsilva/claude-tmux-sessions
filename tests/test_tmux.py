import pytest
from tmux_sessions.tmux import Tmux, TmuxUnavailable

SEP = "<|>"


def test_parses_list_sessions_with_unit_separator(fake_runner):
    line = SEP.join(["demo api (2)", "100", "200", "1", "2"])
    r = fake_runner({"list-sessions": line + "\n"})
    s = Tmux(runner=r).list_sessions()
    assert s[0].name == "demo api (2)" and s[0].attached and s[0].windows == 2


def test_refuses_send_keys(fake_runner):
    t = Tmux(runner=fake_runner())
    with pytest.raises(PermissionError):
        t._run(["send-keys", "-t", "x", "ls"])


def test_refuses_kill_session(fake_runner):
    r = fake_runner()
    with pytest.raises(PermissionError):
        Tmux(runner=r)._run(["kill-session", "-t", "x"])
    assert r.calls == []


def test_no_server_raises_unavailable(fake_runner):
    with pytest.raises(TmuxUnavailable):
        Tmux(runner=fake_runner(rc=1, err="no server running on /tmp/x")).list_sessions()


def test_capture_history_flag(fake_runner):
    r = fake_runner()
    Tmux(runner=r).capture("%3", history=50)
    assert "-S" in r.calls[0] and "-50" in r.calls[0]
