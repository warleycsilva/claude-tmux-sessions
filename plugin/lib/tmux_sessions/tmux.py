"""Read-only tmux client. Only an allowlist of subcommands can ever run."""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass

ALLOWED = frozenset({"list-sessions", "list-panes", "capture-pane", "display-message"})
SEP = "<|>"


class TmuxUnavailable(RuntimeError):
    """tmux is there but could not be queried."""


class TmuxAbsent(TmuxUnavailable):
    """No tmux binary or no tmux server. tmux is optional, so the core carries on without it."""


@dataclass
class TmuxSession:
    name: str
    created: int
    activity: int
    attached: bool
    windows: int


@dataclass
class TmuxPane:
    session: str
    window_index: int
    window_active: bool
    pane_active: bool
    pane_id: str
    pane_pid: int
    current_command: str
    current_path: str
    start_command: str
    start_path: str
    dead: bool


def _int(s: str) -> int:
    try:
        return int(s)
    except ValueError:
        return 0


class Tmux:
    def __init__(self, runner=subprocess.run, binary: str | None = None):
        self.runner = runner
        self.binary = binary or os.environ.get("TMUX_SESSIONS_TMUX", "tmux")

    def _run(self, args: list[str]) -> str:
        if not args or args[0] not in ALLOWED:
            raise PermissionError(f"tmux subcommand not allowed: {args[:1]}")
        try:
            r = self.runner([self.binary, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3)
        except subprocess.TimeoutExpired as e:
            raise TmuxUnavailable(str(e)) from e
        except OSError as e:
            raise TmuxAbsent(str(e)) from e
        if r.returncode != 0:
            err = (r.stderr or "").strip()
            if "no server" in err or "error connecting" in err or "failed to connect" in err:
                raise TmuxAbsent(err)
            raise RuntimeError(err or f"tmux exited {r.returncode}")
        return r.stdout

    def list_sessions(self) -> list[TmuxSession]:
        fmt = SEP.join(["#{session_name}", "#{session_created}", "#{session_activity}", "#{session_attached}", "#{session_windows}"])
        out = self._run(["list-sessions", "-F", fmt])
        res = []
        for line in out.splitlines():
            p = line.split(SEP)
            if len(p) < 5:
                continue
            res.append(TmuxSession(p[0], _int(p[1]), _int(p[2]), _int(p[3]) > 0, _int(p[4])))
        return res

    def list_panes(self) -> list[TmuxPane]:
        fmt = SEP.join([
            "#{session_name}", "#{window_index}", "#{window_active}", "#{pane_active}", "#{pane_id}",
            "#{pane_pid}", "#{pane_current_command}", "#{pane_current_path}", "#{pane_start_command}",
            "#{pane_start_path}", "#{pane_dead}",
        ])
        out = self._run(["list-panes", "-a", "-F", fmt])
        res = []
        for line in out.splitlines():
            p = line.split(SEP)
            if len(p) < 11:
                continue
            res.append(TmuxPane(p[0], _int(p[1]), p[2] == "1", p[3] == "1", p[4], _int(p[5]), p[6], p[7], p[8], p[9], p[10] == "1"))
        return res

    def capture(self, pane_id: str, history: int = 0) -> str:
        args = ["capture-pane", "-p", "-t", pane_id]
        if history > 0:
            args[1:1] = ["-J", "-S", f"-{history}"]
        return self._run(args)
