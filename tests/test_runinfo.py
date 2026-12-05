import shutil
from pathlib import Path

from tmux_sessions.runinfo import resolve_run, status_files, summarize, task_heading
from tmux_sessions.tmux import TmuxPane

FIX = Path(__file__).parent / "fixtures" / "runs"


def pane(start_command, start_path="/"):
    return TmuxPane("s", 0, True, True, "%1", 1, "claude", "/x", start_command, start_path, False)


def mk_run(tmp_path, role="review-r2", name="review-two"):
    run = tmp_path / "run"
    run.mkdir()
    task = run / f"task-{role}.md"
    task.write_text("# Task: sync the demo branch…\nrest\n")
    script = run / "start-claude-review2.sh"
    script.write_text(f'#!/bin/bash\ncd "/tmp/wt"\nexec claude --name "{name}" -- "$(cat {task})"\n')
    return run, script, task


def test_resolves_absolute_start_command(tmp_path):
    run, script, task = mk_run(tmp_path)
    r = resolve_run("x", None, pane(str(script)), [])
    assert r.start_script == script and r.task_file == task and r.role == "review-r2" and r.worktree == "/tmp/wt"


def test_resolves_relative_start_command_with_start_path(tmp_path):
    run, script, _ = mk_run(tmp_path)
    r = resolve_run("x", None, pane("./start-claude-review2.sh", str(run)), [])
    assert r.start_script == script


def test_resolves_bash_wrapper_exec_zsh(tmp_path):
    run, script, _ = mk_run(tmp_path)
    r = resolve_run("x", None, pane(f'"bash {script}; exec zsh"'), [])
    assert r.start_script == script


def test_falls_back_to_name_grep(tmp_path):
    run, script, _ = mk_run(tmp_path, name="demo api (2)")
    r = resolve_run("demo api", "demo api (2)", pane(""), [tmp_path])
    assert r and r.start_script == script


def test_role_from_task_file(tmp_path):
    run, script, _ = mk_run(tmp_path)
    (run / "DONE-review-r2").write_text("ok\n")
    (run / "DONE").write_text("no")
    r = resolve_run("x", None, pane(str(script)), [])
    sf = status_files(run, r.role)
    assert [s.name for s in sf] == ["DONE-review-r2"] and sf[0].first_line == "ok"


def test_task_heading_strips_hash_and_prefix(tmp_path):
    p = tmp_path / "t.md"
    p.write_text("# Task: sync the demo branch…\n")
    assert task_heading(p) == "sync the demo branch…"
    p.write_text("\n## Task (plan): abc\n")
    assert task_heading(p) == "abc"


def test_summary_fallbacks(tmp_path):
    run, script, _ = mk_run(tmp_path)
    r = resolve_run("x", None, pane(str(script)), [])
    assert summarize(r, "/a/b", "br", "n") == "sync the demo branch…"
    assert summarize(None, "/home/user/projects/demo-api", "fix/y", "n") == "demo-api @ fix/y"
    assert summarize(None, "", None, "name") == "name"
    assert len(summarize(None, "/a/" + "x" * 100, None, "n")) <= 60
