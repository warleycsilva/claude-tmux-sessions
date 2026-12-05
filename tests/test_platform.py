"""Platform independence: no /proc, no psutil, no tmux, Windows style paths."""
import io
import json
import os
import subprocess

import pytest

from conftest import make_proc
from logfix import dump, user
from tmux_sessions import procs
from tmux_sessions.cli import main
from tmux_sessions.collect import Deps, collect, collect_one, default_roots
from tmux_sessions.logs.reader import iter_lines_reverse
from tmux_sessions.paths import basename, find_transcript, slug
from tmux_sessions.registry import load_registry
from tmux_sessions.tmux import Tmux, TmuxAbsent, TmuxUnavailable
from v02fix import CWD, NOW, bare_system, core_deps, home_with, msg, no_tmux, prompt, usage

REC = [prompt("hello"), msg("m1", usage(10, 10), gitBranch="feat/demo", cwd=CWD)]


def run(argv, deps):
    out, err = io.StringIO(), io.StringIO()
    return main(argv, deps=deps, out=out, err=err), out.getvalue(), err.getvalue()


def test_lists_without_proc_psutil_or_tmux(monkeypatch, tmp_path):
    d = core_deps(monkeypatch, tmp_path, [(101, {"status": "busy"}, REC), (102, {}, None)])
    infos = collect(deps=d)
    assert [(i.name, i.state, i.source) for i in infos] == [("demo-101", "active", "registry"), ("demo-102", "idle", "registry")]
    i = infos[0]
    assert i.pane is None and i.claude.pid == 101 and i.claude.rc is False and i.claude.rc_known is False
    assert i.transcript and i.duration_sec == 3600 and i.branch == "feat/demo" and i.branch_source == "transcript"


def test_cli_works_without_tmux(monkeypatch, tmp_path):
    d = core_deps(monkeypatch, tmp_path, [(101, {}, REC)])
    rc, out, _ = run(["list", "--color", "never"], d)
    assert rc == 0 and "demo-101" in out
    rc, out, _ = run(["demo-101", "--color", "never"], d)
    assert rc == 0 and "Reason" in out and "unknown (process arguments not readable" in out
    rc, out, _ = run(["logs", "demo-101", "--color", "never", "--no-pager"], d)
    assert rc == 0 and "hello" in out
    rc, _, err = run(["show", "demo-10x"], d)
    assert rc == 2 and "demo-101" in err


def test_logs_without_tmux_or_transcript(monkeypatch, tmp_path):
    d = core_deps(monkeypatch, tmp_path, [(101, {}, None)])
    rc, out, _ = run(["logs", "demo-101", "--color", "never"], d)
    assert rc == 0 and "no transcript found" in out


def test_nothing_at_all_is_an_empty_list(monkeypatch, tmp_path):
    d = core_deps(monkeypatch, tmp_path, [])
    rc, out, _ = run(["list", "--json"], d)
    assert rc == 0 and json.loads(out)["sessions"] == []


def test_dead_and_reused_pids_are_ignored_in_fallback(monkeypatch, tmp_path):
    home = home_with(tmp_path, [(101, {}, None), (102, {}, None), (103, {"startedAt": 1000}, None)])
    proc = bare_system(monkeypatch, tmp_path, alive={101, 103}, age=999999999)
    # 103 was created 5 s ago, long after its registry session started: the pid was reused
    monkeypatch.setattr(procs, "etime_seconds", lambda pid: 5 if pid == 103 else 7200)
    assert [e.pid for e in load_registry(home, proc)] == [101]


def test_non_positive_pid_is_never_signalled(monkeypatch, tmp_path):
    bare_system(monkeypatch, tmp_path)
    monkeypatch.setattr(procs.os, "kill", lambda *a: pytest.fail("signalled"))
    assert not procs.BasicProc().alive(0) and not procs.BasicProc().alive(-1)


def test_windows_never_uses_os_kill(monkeypatch, tmp_path):
    bare_system(monkeypatch, tmp_path)
    monkeypatch.setattr(procs, "IS_WINDOWS", True)
    monkeypatch.setattr(procs.os, "kill", lambda *a: pytest.fail("os.kill sends a console event on Windows"))
    monkeypatch.setattr(procs, "_windows_process", lambda pid: (pid == 7, NOW - 100))
    b = procs.BasicProc()
    assert b.alive(7) and not b.alive(8)
    assert b.same_process(7, None, int((NOW - 50) * 1000)) and not b.same_process(7, None, int((NOW - 500) * 1000))
    assert b.cmdline(7) is None and b.find_claude(7) is None


def test_windows_paths_from_records(monkeypatch, tmp_path):
    win = r"C:\Users\user\project"
    assert slug(win) == "C--Users-user-project" and basename(win + "\\") == "project"
    recs = [msg("m1", usage(1, 1), [{"type": "tool_use", "id": "t", "name": "Edit", "input": {"file_path": win + r"\src\app.py"}}])]
    d = core_deps(monkeypatch, tmp_path, [(101, {"name": None}, recs)], cwd=win)
    i = collect(deps=d)[0]
    assert i.name == "project" and i.summary == "project" and i.files == ["app.py"]


def test_transcript_found_by_session_id_when_folder_differs(tmp_path):
    d = tmp_path / "projects" / "some-other-folder"
    d.mkdir(parents=True)
    dump(d / "abc.jsonl", [user("x")])
    assert find_transcript(tmp_path, "abc", "/home/user/project") == d / "abc.jsonl"
    assert find_transcript(tmp_path, "*", "") is None and find_transcript(tmp_path, "../abc", "") is None


def test_cwd_comes_from_records_when_registry_has_none(monkeypatch, tmp_path):
    home = home_with(tmp_path, [(101, {"cwd": "", "name": None}, [msg("m", cwd="/home/user/other-name")])])
    proc = bare_system(monkeypatch, tmp_path, alive={101})
    d = Deps(tmux=None, claude_home=home, proc=proc, roots=[], branch=lambda c: None)
    assert collect(deps=d)[0].cwd == "/home/user/other-name"


def test_duplicate_names_are_made_unique(monkeypatch, tmp_path):
    d = core_deps(monkeypatch, tmp_path, [(101, {"name": "demo"}, None), (102, {"name": "demo"}, None)])
    names = sorted(i.name for i in collect(deps=d))
    assert len(set(names)) == 2 and "demo" in names
    assert all(collect_one(n, d) for n in names)


def test_registry_without_status_is_unknown(monkeypatch, tmp_path):
    d = core_deps(monkeypatch, tmp_path, [(101, {"status": None}, None)])
    i = collect(deps=d)[0]
    assert (i.state, i.reason) == ("unknown", "unknown")
    assert "1 unknown" in run(["list", "--color", "never"], d)[1]


def test_missing_or_dead_tmux_is_absent_but_a_hung_tmux_is_an_error():
    with pytest.raises(TmuxAbsent):
        no_tmux().list_sessions()

    def hung(*a, **k):
        raise subprocess.TimeoutExpired("tmux", 3)

    with pytest.raises(TmuxUnavailable) as e:
        Tmux(runner=hung).list_sessions()
    assert not isinstance(e.value, TmuxAbsent)


class FakePsutil:
    class Error(Exception):
        pass

    def __init__(self, table):
        self.table = table  # pid -> (created, argv, child pids)

    def pid_exists(self, pid):
        return pid in self.table

    def Process(self, pid):
        lib = self
        if pid not in self.table:
            raise self.Error

        class P:
            def __init__(self, pid):
                self.pid = pid

            def create_time(self):
                return lib.table[self.pid][0]

            def cmdline(self):
                return lib.table[self.pid][1]

            def children(self, recursive=False):
                out, todo = [], list(lib.table[self.pid][2])
                while todo:
                    c = todo.pop(0)
                    out.append(P(c))
                    todo += lib.table[c][2]
                return out

        return P(pid)


def test_psutil_is_preferred_over_proc(monkeypatch, tmp_path):
    lib = FakePsutil({101: (NOW - 7200, ["claude", "--remote-control"], [])})
    missing = tmp_path / "no-proc"
    monkeypatch.setattr(procs, "psutil", lib)
    monkeypatch.setattr(procs, "DEFAULT_PROC", missing)
    home = home_with(tmp_path, [(101, {}, None), (102, {}, None)])
    d = Deps(tmux=no_tmux(), claude_home=home, proc=missing, roots=[], now=lambda: NOW, branch=lambda c: None)
    i, = collect(deps=d)
    assert i.claude.rc is True and i.claude.rc_known is True and i.claude.etime_sec > 0


def test_psutil_pid_reuse_and_descendants(monkeypatch, tmp_path):
    monkeypatch.setattr(procs, "DEFAULT_PROC", tmp_path / "no-proc")
    b = procs.PsutilProc(FakePsutil({1: (50.0, ["zsh"], [2]), 2: (60.0, ["/opt/bin/claude"], [])}))
    assert b.find_claude(1) == 2 and b.find_claude(99) is None
    assert b.same_process(2, None, 100_000) and not b.same_process(2, None, 20_000)


def test_backend_selection(monkeypatch, tmp_path):
    fake = make_proc(tmp_path / "proc", {})
    assert isinstance(procs.backend(fake), procs.FsProc)
    monkeypatch.setattr(procs, "DEFAULT_PROC", tmp_path / "none")
    monkeypatch.setattr(procs, "psutil", None)
    assert isinstance(procs.backend(tmp_path / "none"), procs.BasicProc)


@pytest.mark.parametrize("text,seconds", [("05:09", 309), ("01:02:03", 3723), ("2-00:00:01", 172801), ("x", None), ("", None)])
def test_parse_posix_etime(text, seconds):
    assert procs.parse_etime(text) == seconds


def test_reverse_reader_without_pread(monkeypatch, tmp_path):
    monkeypatch.delattr(os, "pread", raising=False)
    p = tmp_path / "f"
    p.write_bytes(b"a\nbb\nccc\n")
    assert list(iter_lines_reverse(p, block=2)) == [b"ccc", b"bb", b"a"]


def test_run_roots_use_platform_separator(monkeypatch):
    monkeypatch.setenv("TMUX_SESSIONS_RUN_ROOTS", os.pathsep.join(["/a", "/b"]))
    assert len(default_roots()) == 2
