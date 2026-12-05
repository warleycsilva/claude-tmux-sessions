"""Allowlist parser: transcript records -> LogEvent. Everything else is ignored."""
from __future__ import annotations

import os
import re
from typing import Optional
from urllib.parse import urlsplit

from ..redact import redact
from .model import LogEvent

ALLOWED_TYPES = frozenset({"user", "assistant", "system", "attachment"})
_TOP = re.compile(rb'^\{\s*"type"\s*:\s*"([^"]{1,64})"')
META_PREFIXES = ("<system-reminder>", "Base directory for this skill", "Another ", "<command-name>", "<local-command", "Caveat:")
MAX_RESULT_CHARS = 20000


def quick_type(line: bytes) -> Optional[str]:
    """Top-level type without json.loads when the record starts with {"type":"..."}."""
    m = _TOP.match(line)
    return m.group(1).decode() if m else None


def _home(p: str) -> str:
    h = os.path.expanduser("~")
    return "~" + p[len(h):] if p.startswith(h) else p


def _cut(s: str, n: int = 100) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


_SECRET_KEY = re.compile(r"(?i)(senha|password|passwd|secret|token|api[_-]?key|credential)")


def _redact_obj(o, key: str = ""):
    """Redact string leaves BEFORE serialising, so JSON escapes (\\") cannot defeat the regexes."""
    if isinstance(o, str):
        if key and _SECRET_KEY.search(key) and o.strip() and not o.startswith("«"):
            return "«redacted:generic»"
        return redact(o)
    if isinstance(o, dict):
        return {k: _redact_obj(v, str(k)) for k, v in o.items()}
    if isinstance(o, list):
        return [_redact_obj(v, key) for v in o]
    return o


def tool_summary(name: str, inp: dict) -> str:
    inp = inp if isinstance(inp, dict) else {}
    s: str
    if name == "Bash":
        cmd = str(inp.get("command", "")).splitlines()[0] if inp.get("command") else ""
        d = inp.get("description")
        s = cmd + (f"  ({d})" if d else "")
    elif name in ("Read", "Write", "Edit", "NotebookEdit", "MultiEdit"):
        s = _home(str(inp.get("file_path") or inp.get("notebook_path") or ""))
    elif name == "Grep":
        s = str(inp.get("pattern", "")) + (f"  {_home(str(inp['path']))}" if inp.get("path") else "")
    elif name == "Glob":
        s = str(inp.get("pattern", ""))
    elif name in ("Agent", "Task"):
        s = str(inp.get("description", ""))
    elif name == "Skill":
        s = str(inp.get("skill", ""))
    elif name == "WebFetch":
        u = str(inp.get("url", ""))
        try:
            sp = urlsplit(u)
            s = f"{sp.scheme}://{sp.netloc}{sp.path}"
        except ValueError:
            s = u.split("?")[0]
    elif name.startswith("mcp__"):
        parts = name.split("__")
        s = f"{parts[1]} · {'__'.join(parts[2:])}"
        return _cut(redact(s))
    else:
        s = ", ".join(inp.keys())
    return _cut(redact(s.replace("\n", " ")))


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    out = []
    if isinstance(content, list):
        for b in content:
            if isinstance(b, dict):
                if b.get("type") == "text":
                    out.append(str(b.get("text", "")))
                elif b.get("type") == "tool_reference":
                    out.append(f"[tool: {b.get('tool_name', '?')}]")
    return "\n".join(out)


def _first_useful(text: str) -> str:
    for l in text.splitlines():
        l = re.sub(r"<[^>]+>", "", l).strip()
        if l:
            return l
    return ""


def _collapse_paste(text: str) -> str:
    def rep(m):
        n = m.group(1).count("\n") + 1
        return f"[pasted: {n} lines]"
    return re.sub(r"<pasted_content[^>]*>([\s\S]*?)</pasted_content[^>]*>", rep, text)


def _user(rec: dict, seq: int, ts: str) -> list[LogEvent]:
    msg = rec.get("message") or {}
    content = msg.get("content")
    if isinstance(content, list):
        res = []
        for b in content:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                body = redact(_content_text(b.get("content", "")))
                lines = body.count("\n") + 1 if body else 0
                res.append(LogEvent(seq, ts, "tool_result", body[:MAX_RESULT_CHARS], tool_id=b.get("tool_use_id"),
                                    is_error=b.get("is_error"), extra_lines=lines))
        if res:
            return res
    text = _content_text(content)
    if not text.strip():
        return []
    origin = (rec.get("origin") or {}).get("kind") if isinstance(rec.get("origin"), dict) else None
    if rec.get("isCompactSummary"):
        return [LogEvent(seq, ts, "system", "compaction summary", sub="compaction")]
    stripped = text.lstrip()
    if stripped.startswith("<task-notification>") or origin == "task-notification":
        return [LogEvent(seq, ts, "system", redact(_first_useful(text)), sub="notification")]
    if origin == "peer":
        return [LogEvent(seq, ts, "system", "message from another session\n" + redact(text), sub="peer")]
    if stripped.startswith("[Request interrupted by user"):
        return [LogEvent(seq, ts, "system", "interrupted by user", sub="interrupt")]
    if rec.get("isMeta") or stripped.startswith(META_PREFIXES):
        return [LogEvent(seq, ts, "meta", redact(text))]
    return [LogEvent(seq, ts, "user", redact(_collapse_paste(text)))]


def _assistant(rec: dict, seq: int, ts: str) -> list[LogEvent]:
    msg = rec.get("message") or {}
    mid, model = msg.get("id"), msg.get("model")
    res = []
    content = msg.get("content")
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    for b in content or []:
        if not isinstance(b, dict):
            continue
        t = b.get("type")
        if t == "text" and str(b.get("text", "")).strip():
            res.append(LogEvent(seq, ts, "assistant", redact(str(b["text"])), msg_id=mid, model=model))
        elif t == "thinking":
            res.append(LogEvent(seq, ts, "thinking", redact(str(b.get("thinking", ""))), msg_id=mid, model=model))
        elif t == "tool_use":
            name = str(b.get("name", "?"))
            inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            import json as _j
            det = redact("\n".join(_j.dumps(_redact_obj(inp), ensure_ascii=False, indent=2).splitlines()[:40]))
            res.append(LogEvent(seq, ts, "tool_call", tool_summary(name, inp), tool=name, tool_id=b.get("id"),
                                msg_id=mid, model=model, detail=det))
    return res


def _system(rec: dict, seq: int, ts: str) -> list[LogEvent]:
    st = rec.get("subtype")
    if st == "turn_duration":
        from ..timefmt import fmt_duration
        ms = rec.get("durationMs")
        if isinstance(ms, (int, float)):
            return [LogEvent(seq, ts, "system", f"⏱ turn {fmt_duration(int(ms // 1000))}", sub="turn")]
        return []
    if st == "compact_boundary":
        return [LogEvent(seq, ts, "system", "── conversation compacted ──", sub="compaction")]
    if st == "informational":
        return [LogEvent(seq, ts, "system", redact(str(rec.get("content", ""))), sub="info")]
    return [LogEvent(seq, ts, "meta", redact(str(rec.get("content") or st or "")), sub="hidden-system")]


def _attachment(rec: dict, seq: int, ts: str) -> list[LogEvent]:
    a = rec.get("attachment") or {}
    if a.get("type") == "queued_command" and isinstance(a.get("prompt"), str):
        return [LogEvent(seq, ts, "user", redact(a["prompt"]), sub="queued")]
    return [LogEvent(seq, ts, "meta", f"attachment: {a.get('type', '?')}", sub="attachment")]


def parse_record(rec: dict, seq: int) -> list[LogEvent]:
    t = rec.get("type")
    ts = str(rec.get("timestamp") or "")
    if t == "user":
        return _user(rec, seq, ts)
    if t == "assistant":
        return _assistant(rec, seq, ts)
    if t == "system":
        return _system(rec, seq, ts)
    if t == "attachment":
        return _attachment(rec, seq, ts)
    return []
