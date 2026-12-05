import subprocess

import pytest


class Result:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


class FakeRunner:
    """Replaces subprocess.run for the Tmux client; records every call."""

    def __init__(self, outputs=None, rc=0, err=""):
        self.outputs = outputs or {}
        self.rc, self.err = rc, err
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        return Result(self.rc, self.outputs.get(argv[1], ""), self.err)


@pytest.fixture
def fake_runner():
    return FakeRunner


def make_proc(root, procs):
    """procs: {pid: (ppid, starttime, argv)} -> fake /proc tree under root."""
    for pid, (ppid, start, argv) in procs.items():
        d = root / str(pid)
        d.mkdir(parents=True, exist_ok=True)
        fields = ["S", str(ppid)] + ["0"] * 17 + [str(start)] + ["0"] * 5
        (d / "stat").write_text(f"{pid} (my comm) " + " ".join(fields) + "\n")
        (d / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")
    return root


class FakeTmuxClient:
    """Same surface as Tmux for collect(): no subprocess at all."""

    def __init__(self, sessions, panes, screens):
        self._s, self._p, self._screens = sessions, panes, screens
        self.captured = []

    def list_sessions(self):
        return self._s

    def list_panes(self):
        return self._p

    def capture(self, pane_id, history=0):
        self.captured.append(pane_id)
        return self._screens.get(pane_id, "")
