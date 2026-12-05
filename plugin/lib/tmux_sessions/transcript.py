"""One pass over a transcript (and its subagent files) to collect session facts. Read-only."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, Optional

from .logs.parse import quick_type
from .logs.query import parse_ts
from .paths import basename
from .redact import redact

MAX_LINE = 8 << 20
WANTED = frozenset({"user", "assistant", "system", "cost-state", "queue-operation"})
AGENT_TOOLS = ("Agent", "Task")
FILE_TOOLS = ("Read", "Edit", "Write", "Grep", "Glob")
FILES_KEPT = 8


@dataclass
class Message:
    model: str
    usage: dict
    ts: float
    after_cost: bool = False  # first seen after the last cost-state record


@dataclass
class AgentCall:
    tool_id: str
    description: str = ""
    agent_type: Optional[str] = None
    agent_id: Optional[str] = None
    background: bool = False
    result: Optional[str] = None  # completed | async_launched | failed
    notified: Optional[str] = None  # status from a later task notification


@dataclass
class Scan:
    messages: dict = field(default_factory=dict)  # message id -> Message (deduplicated)
    cost_state: Optional[dict] = None
    cost_state_ts: float = 0.0
    pending: dict = field(default_factory=dict)  # tool id -> (tool name, message id, ts)
    queue: list = field(default_factory=list)  # [is a human prompt, content, ts]
    agents: dict = field(default_factory=dict)  # tool id -> AgentCall
    files: dict = field(default_factory=dict)  # file name -> None, oldest first
    cwd: Optional[str] = None
    branch: Optional[str] = None
    context: Optional[tuple] = None  # (model, usage) of the newest message
    last_ts: float = 0.0

    def queued_prompts(self, since: float = 0.0) -> int:
        return sum(1 for human, _c, ts in self.queue if human and ts >= since)

    def pending_tools(self, since: float = 0.0) -> list:
        return [name for name, _m, ts in self.pending.values() if ts >= since or not ts]


def records(path) -> Iterator[dict]:
    """Complete JSON object lines. Large records and unrelated record types are skipped."""
    try:
        f = open(path, "rb")
    except OSError:
        return
    with f:
        for line in f:
            if not line.endswith(b"\n") or len(line) > MAX_LINE:
                continue
            qt = quick_type(line)
            if qt is not None and qt not in WANTED:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict) and rec.get("type") in WANTED:
                yield rec


def _epoch(rec: dict) -> float:
    d = parse_ts(str(rec.get("timestamp") or ""))
    return d.timestamp() if d else 0.0


def _blocks(rec: dict) -> list:
    msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
    c = msg.get("content")
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


def add_usage(messages: dict, rec: dict, ts: float, after_cost: bool) -> None:
    """Count each message.id once. Transcripts repeat the usage on every content block line."""
    msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
    mid, usage, model = msg.get("id"), msg.get("usage"), msg.get("model")
    if not mid or not isinstance(usage, dict) or model == "<synthetic>":
        return
    old = messages.get(mid)
    if old is None:
        messages[mid] = Message(str(model or ""), dict(usage), ts, after_cost)
        return
    for k, v in usage.items():  # keep the largest value seen for each counter
        if isinstance(v, int) and v > (old.usage.get(k) or 0):
            old.usage[k] = v
        elif k not in old.usage:
            old.usage[k] = v


def _add_file(scan: Scan, path) -> None:
    name = basename(path) if isinstance(path, str) else ""
    if not name or name in (".", ".."):
        return
    name = redact(name)
    scan.files.pop(name, None)
    scan.files[name] = None


def _tool_files(scan: Scan, tool: str, inp: dict) -> None:
    if tool in ("Read", "Edit", "Write"):
        _add_file(scan, inp.get("file_path"))
    elif tool in ("Grep", "Glob"):
        p = inp.get("path")  # only when it names a file; directories are not listed
        if isinstance(p, str) and re.search(r"[^\\/.]\.[A-Za-z0-9]{1,8}$", p):
            _add_file(scan, p)


_TAG = {k: re.compile(rf"<{k}>\s*([^<]*?)\s*</{k}>") for k in ("task-id", "tool-use-id", "status")}


def _notification(scan: Scan, text: str) -> None:
    for chunk in text.split("<task-notification>")[1:]:
        chunk = chunk.split("</task-notification>")[0]
        found = {k: (m.group(1) if (m := p.search(chunk)) else None) for k, p in _TAG.items()}
        if not found["status"]:
            continue
        for call in scan.agents.values():
            if call.tool_id == found["tool-use-id"] or (call.agent_id and call.agent_id == found["task-id"]):
                call.notified = found["status"]


def _assistant(scan: Scan, rec: dict, ts: float, after_cost: bool) -> None:
    add_usage(scan.messages, rec, ts, after_cost)
    if rec.get("isSidechain"):
        return
    msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
    mid = msg.get("id")
    if isinstance(msg.get("usage"), dict) and msg.get("model") != "<synthetic>":
        scan.context = (str(msg.get("model") or ""), msg["usage"])
    # a newer model message means earlier calls are no longer in flight
    for tid in [t for t, (_n, m, _ts) in scan.pending.items() if m != mid]:
        del scan.pending[tid]
    for b in _blocks(rec):
        if b.get("type") != "tool_use" or not b.get("id"):
            continue
        name = str(b.get("name", "?"))
        inp = b.get("input") if isinstance(b.get("input"), dict) else {}
        scan.pending[b["id"]] = (name, mid, ts)
        if name in AGENT_TOOLS:
            scan.agents[b["id"]] = AgentCall(b["id"], str(inp.get("description", "")), inp.get("subagent_type"),
                                             background=bool(inp.get("run_in_background")))
        elif name in FILE_TOOLS:
            _tool_files(scan, name, inp)


def _user(scan: Scan, rec: dict) -> None:
    if rec.get("isSidechain"):
        return
    msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
    results = [b for b in _blocks(rec) if b.get("type") == "tool_result"]
    extra = rec.get("toolUseResult") if isinstance(rec.get("toolUseResult"), dict) else {}
    for b in results:
        tid = b.get("tool_use_id")
        scan.pending.pop(tid, None)
        call = scan.agents.get(tid)
        if call is None:
            continue
        call.agent_id = extra.get("agentId") or call.agent_id
        call.agent_type = extra.get("agentType") or call.agent_type
        if b.get("is_error"):
            call.result = "failed"
        elif extra.get("status") == "async_launched" or extra.get("isAsync"):
            call.result, call.background = "async_launched", True
        else:
            call.result = "completed"
    if results:
        return
    content = msg.get("content")
    text = content if isinstance(content, str) else "\n".join(str(b.get("text", "")) for b in _blocks(rec))
    if "<task-notification>" in text:
        _notification(scan, text)
    elif text.strip() and not rec.get("isMeta"):
        scan.pending.clear()  # a new prompt or an interruption ends the previous turn


def _queue(scan: Scan, rec: dict, ts: float) -> None:
    op, content = rec.get("operation"), rec.get("content")
    if op == "enqueue":
        text = content if isinstance(content, str) else ""
        if "<task-notification>" in text:
            _notification(scan, text)
        scan.queue.append([not text.lstrip().startswith("<"), text, ts])
    elif op in ("dequeue", "remove", "popAll") and scan.queue:
        if op == "popAll":
            scan.queue.clear()
            return
        idx = next((i for i, q in enumerate(scan.queue) if content and q[1] == content), 0)
        del scan.queue[idx]


def scan(path) -> Scan:
    s = Scan()
    for rec in records(path):
        t = rec["type"]
        ts = _epoch(rec)
        if t == "cost-state":
            if isinstance(rec.get("totalCostUSD"), (int, float)):
                s.cost_state, s.cost_state_ts = rec, s.last_ts
                for m in s.messages.values():
                    m.after_cost = False
            # written when a process stops: nothing from before it is still running or queued
            s.pending.clear()
            s.queue.clear()
            continue
        s.last_ts = max(s.last_ts, ts)
        if isinstance(rec.get("cwd"), str) and rec["cwd"] and not rec.get("isSidechain"):
            s.cwd = rec["cwd"]
        if isinstance(rec.get("gitBranch"), str) and rec["gitBranch"] and not rec.get("isSidechain"):
            s.branch = rec["gitBranch"] if rec["gitBranch"] != "HEAD" else None
        if t == "assistant":
            _assistant(s, rec, ts, s.cost_state is not None)
        elif t == "user":
            _user(s, rec)
        elif t == "queue-operation":
            _queue(s, rec, ts)
        elif t == "system" and rec.get("subtype") == "compact_boundary":
            s.context = None  # unknown until the next model message
    return s


@dataclass
class SubagentFile:
    agent_id: str
    tool_id: Optional[str]
    description: str
    agent_type: Optional[str]
    mtime: float
    messages: dict


def subagent_files(transcript, seen_ids=(), cost_ts: float = 0.0) -> list:
    """Child transcripts under <session>/subagents/. Messages already counted elsewhere are skipped."""
    root = Path(transcript).with_suffix("") / "subagents"
    if not root.is_dir():
        return []
    seen = set(seen_ids)
    out = []
    for p in sorted(root.rglob("agent-*.jsonl")):
        try:
            mtime = p.stat().st_mtime
        except OSError:
            continue
        try:
            meta = json.loads(p.with_name(p.stem + ".meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        meta = meta if isinstance(meta, dict) else {}
        messages: dict = {}
        for rec in records(p):
            if rec["type"] == "assistant":
                ts = _epoch(rec)
                add_usage(messages, rec, ts, ts > cost_ts)
        messages = {k: v for k, v in messages.items() if k not in seen}
        seen.update(messages)
        out.append(SubagentFile(p.stem[len("agent-"):], meta.get("toolUseId"), str(meta.get("description", "")),
                                meta.get("agentType"), mtime, messages))
    return out
