"""Synthetic builders for the v0.2 tests (no real data)."""
import json
from pathlib import Path

from logfix import dump
from tmux_sessions import procs
from tmux_sessions.collect import Deps
from tmux_sessions.paths import slug
from tmux_sessions.tmux import Tmux

CWD = "/home/user/project"
NOW = 1_767_277_000.0  # shortly after the fixture timestamps


def ts(minute, second=0):
    return f"2026-01-01T14:{minute:02d}:{second:02d}Z"


def usage(inp=0, out=0, read=0, write=0, hour=0):
    u = {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": read, "cache_creation_input_tokens": write}
    if hour:
        u["cache_creation"] = {"ephemeral_1h_input_tokens": hour, "ephemeral_5m_input_tokens": write - hour}
    return u


def msg(mid, use=None, blocks=None, model="claude-opus-5-5", minute=1, **kw):
    m = {"id": mid, "role": "assistant", "model": model, "content": blocks or [{"type": "text", "text": "ok"}]}
    if use is not None:
        m["usage"] = use
    return {"parentUuid": None, "type": "assistant", "timestamp": ts(minute), "message": m, **kw}


def call(tid, name, inp):
    return {"type": "tool_use", "id": tid, "name": name, "input": inp}


def result(tid, extra=None, error=False, minute=2):
    r = {"parentUuid": None, "type": "user", "timestamp": ts(minute),
         "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": "done", "is_error": error}]}}
    if extra:
        r["toolUseResult"] = extra
    return r


def prompt(text, minute=0, **kw):
    return {"parentUuid": None, "type": "user", "timestamp": ts(minute), "message": {"role": "user", "content": text}, **kw}


def cost_state(total, models, **kw):
    return {"type": "cost-state", "sessionId": "x", "totalCostUSD": total, "totalDuration": 90000, "hasUnknownModelCost": False,
            "modelUsage": {m: {"inputTokens": 1, "outputTokens": 2, "cacheReadInputTokens": 3, "cacheCreationInputTokens": 4, "costUSD": c}
                           for m, c in models.items()}, **kw}


def queue(op, content=None, minute=3):
    r = {"type": "queue-operation", "operation": op, "timestamp": ts(minute), "sessionId": "x"}
    if content is not None:
        r["content"] = content
    return r


def child(transcript, agent_id, recs, tool_id=None, description="look around"):
    d = Path(transcript).with_suffix("") / "subagents"
    d.mkdir(parents=True, exist_ok=True)
    if tool_id:
        (d / f"agent-{agent_id}.meta.json").write_text(json.dumps({"toolUseId": tool_id, "description": description, "agentType": "general"}))
    return dump(d / f"agent-{agent_id}.jsonl", recs)


def home_with(tmp_path, entries, cwd=CWD):
    """entries: list of (pid, registry fields, transcript records or None)."""
    home = tmp_path / "home"
    (home / "sessions").mkdir(parents=True, exist_ok=True)
    for pid, fields, recs in entries:
        d = {"pid": pid, "sessionId": f"sid-{pid}", "cwd": cwd, "name": f"demo-{pid}", "status": "idle",
             "startedAt": int((NOW - 3600) * 1000), "statusUpdatedAt": int((NOW - 600) * 1000), **fields}
        (home / "sessions" / f"{pid}.json").write_text(json.dumps(d))
        if recs is not None:
            pdir = home / "projects" / slug(d["cwd"] or CWD)
            pdir.mkdir(parents=True, exist_ok=True)
            dump(pdir / f"{d['sessionId']}.jsonl", recs)
    return home


def no_tmux():
    def runner(*a, **k):
        raise FileNotFoundError("tmux")
    return Tmux(runner=runner)


def bare_system(monkeypatch, tmp_path, alive=(), age=7200):
    """No psutil, no /proc: only the basic fallback, on a simulated POSIX system."""
    missing = tmp_path / "no-proc"
    monkeypatch.setattr(procs, "psutil", None)
    monkeypatch.setattr(procs, "DEFAULT_PROC", missing)
    monkeypatch.setattr(procs, "IS_WINDOWS", False)

    def kill(pid, sig):
        assert sig == 0, "only the existence check is allowed"
        if pid not in alive:
            raise ProcessLookupError

    monkeypatch.setattr(procs.os, "kill", kill)
    monkeypatch.setattr(procs, "etime_seconds", lambda pid: age)
    monkeypatch.setattr(procs, "_ps", lambda args: None)
    monkeypatch.setattr(procs.time, "time", lambda: NOW)
    return missing


def core_deps(monkeypatch, tmp_path, entries, branch=None, cwd=CWD):
    home = home_with(tmp_path, entries, cwd)
    proc = bare_system(monkeypatch, tmp_path, alive={e[0] for e in entries}, age=int(3600 + 5))
    return Deps(tmux=no_tmux(), claude_home=home, proc=proc, roots=[], now=lambda: NOW, branch=lambda c: branch)
