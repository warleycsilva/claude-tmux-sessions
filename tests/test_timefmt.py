import pytest
from tmux_sessions.timefmt import fmt_duration


@pytest.mark.parametrize("s,exp", [(45, "45s"), (60, "1m"), (1560, "26m"), (7940, "2h12m"), (97144, "1d02h"), (0, "0s")])
def test_fmt_duration(s, exp):
    assert fmt_duration(s) == exp


def test_none_rejected():
    with pytest.raises(TypeError):
        fmt_duration(None)
