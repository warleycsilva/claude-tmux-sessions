"""Optional read-only MCP server over stdio (newline-delimited JSON-RPC 2.0, standard library only).

It runs only when `tmux-sessions mcp` is started. There are no write tools. Results carry names
instead of full paths, and no process ids, socket paths, screen contents or key files."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Optional

from . import __version__
from . import collect as C
from .logs.model import Stats
from .logs.query import Filter, tail_events
from .logs.source import resolve_source
from .model import SCHEMA_VERSION, SessionInfo, to_json
from .paths import basename
from .redact import redact
from .tmux import TmuxUnavailable

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
LOG_DEFAULT, LOG_MAX, TEXT_MAX = 50, 500, 4000

_WIN_PATH = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]:[\\/]|\\\\)[^\s\"'<>|:*?]+")
_POSIX_PATH = re.compile(r"(?:(?<![A-Za-z0-9_./\\])|(?<=-[A-Za-z]))(?:~|\.{1,2})?/(?:[^\s\"'<>|:;,()\[\]{}/]+/)+[^\s\"'<>|:;,()\[\]{}/]*")


def scrub(text: str, known: tuple = ()) -> str:
    """Redact secrets, then shorten full paths to their last component.

    `known` directories are replaced first, which also covers names containing spaces."""
    text = redact(text or "").replace("file://", "")
    for path in sorted((k for k in known if k and len(basename(k)) < len(k.rstrip("/\\"))), key=len, reverse=True):
        text = text.replace(path.rstrip("/\\"), basename(path))
    text = _WIN_PATH.sub(lambda m: basename(m.group(0)), text)
    return _POSIX_PATH.sub(lambda m: basename(m.group(0)), text)


def _known(info: SessionInfo) -> tuple:
    return (info.cwd or "", str(Path.home()))


def _scrub_all(value, known: tuple = ()):
    if isinstance(value, str):
        return scrub(value, known)
    if isinstance(value, list):
        return [_scrub_all(v, known) for v in value]
    if isinstance(value, dict):
        return {k: _scrub_all(v, known) for k, v in value.items()}
    return value


def public(info: SessionInfo, detail: bool) -> dict:
    """An explicit allowlist of fields, so that new internal fields are never exposed by accident."""
    full = to_json(info)
    keys = ["name", "state", "stateDetail", "reason", "reasonSource", "summary", "branch", "source",
            "durationSec", "idleSec", "lastActivity"]
    if detail:
        keys += ["createdAt", "attached", "branchSource", "pendingTools", "queuedPrompts", "durationSource",
                 "cost", "context", "subagents", "files", "filesTotal"]
    out = {k: full.get(k) for k in keys}
    out["directory"] = basename(info.cwd or "") or None
    out["remoteControl"] = info.claude.rc if info.claude and info.claude.rc_known else None
    if not detail:
        out["costUsd"] = (info.cost or {}).get("usd")
        out["costEstimated"] = (info.cost or {}).get("estimated")
        out["contextPercentApproximate"] = (info.context or {}).get("percent")
        out["subagentsRunning"] = (info.subagents or {}).get("running")
    else:
        out["statusFiles"] = [{"name": f.name, "mtime": f.mtime, "firstLine": f.first_line} for f in info.status_files]
    return _scrub_all(out, _known(info))


class ToolError(Exception):
    pass


def _one(args: dict, deps) -> SessionInfo:
    name = args.get("name")
    if not isinstance(name, str) or not name:
        raise ToolError("argument 'name' is required")
    info = C.collect_one(name, deps)
    if info is None:
        raise ToolError("session not found")
    return info


def list_sessions(args: dict, deps) -> dict:
    f = args.get("filter")
    return {"sessions": [public(i, False) for i in C.collect(f if isinstance(f, str) and f else None, deps)]}


def get_session(args: dict, deps) -> dict:
    return {"session": public(_one(args, deps), True)}


def get_logs(args: dict, deps) -> dict:
    info = _one(args, deps)
    tail = args.get("tail", LOG_DEFAULT)
    tail = max(1, min(LOG_MAX, tail)) if isinstance(tail, int) else LOG_DEFAULT
    src = resolve_source(info, deps)
    if not src.path:
        return {"name": scrub(info.name), "source": "none", "events": []}
    events = tail_events(Path(src.path), tail, Filter(), Stats())
    return {"name": scrub(info.name), "source": src.kind, "events": [
        {"ts": e.ts, "kind": e.kind, "tool": scrub(e.tool) if e.tool else None, "isError": e.is_error,
         "text": scrub(e.text, _known(info))[:TEXT_MAX]} for e in events]}


def get_cost(args: dict, deps) -> dict:
    infos = [_one(args, deps)] if args.get("name") else C.collect(None, deps)
    rows = [{"name": scrub(i.name), "cost": _scrub_all(i.cost)} for i in infos]
    priced = [i.cost for i in infos if i.cost and i.cost.get("usd") is not None]
    return {"sessions": rows, "totalUsd": round(sum(c["usd"] for c in priced), 6),
            "estimated": any(c["estimated"] for c in priced),
            "incomplete": len(priced) < len(infos) or any(c["incomplete"] for c in priced)}


def _schema(properties: dict, required=()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


_NAME = {"type": "string", "description": "exact session name, as returned by list_sessions"}
TOOLS = {
    "list_sessions": (list_sessions, "List Claude Code sessions with state, reason, cost and approximate context use.",
                      _schema({"filter": {"type": "string", "description": "part of the name; accepts * and ?"}})),
    "get_session": (get_session, "Detail of one session. Context use is an approximation.",
                    _schema({"name": _NAME}, ["name"])),
    "get_logs": (get_logs, "Recent conversation events of one session, redacted.",
                 _schema({"name": _NAME, "tail": {"type": "integer", "minimum": 1, "maximum": LOG_MAX}}, ["name"])),
    "get_cost": (get_cost, "Cost of one session, or of all of them, including subagents. Estimates are marked.",
                 _schema({"name": _NAME})),
}


def _error(rid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def handle(msg, deps) -> Optional[dict]:
    """Answer one JSON-RPC message. Notifications and responses get no answer."""
    if not isinstance(msg, dict):
        return _error(None, -32600, "invalid request")
    rid, method = msg.get("id"), msg.get("method")
    if "id" not in msg or method is None:
        return None
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    ok = lambda result: {"jsonrpc": "2.0", "id": rid, "result": result}
    if method == "initialize":
        wanted = params.get("protocolVersion")
        return ok({"protocolVersion": wanted if wanted in PROTOCOLS else PROTOCOLS[0],
                   "capabilities": {"tools": {}},
                   "serverInfo": {"name": "tmux-sessions", "version": __version__}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [{"name": n, "description": d, "inputSchema": s,
                              "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}}
                             for n, (_f, d, s) in TOOLS.items()]})
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or name not in TOOLS:
            return _error(rid, -32602, "unknown tool")
        args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        try:
            data = {"schemaVersion": SCHEMA_VERSION, **TOOLS[name][0](args, deps)}
        except ToolError as e:
            return ok({"content": [{"type": "text", "text": str(e)}], "isError": True})
        except TmuxUnavailable:
            return ok({"content": [{"type": "text", "text": "tmux did not respond"}], "isError": True})
        except Exception as e:  # keep serving; the message may contain paths, so only the type is sent
            return ok({"content": [{"type": "text", "text": f"internal error: {type(e).__name__}"}], "isError": True})
        return ok({"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                   "structuredContent": data, "isError": False})
    return _error(rid, -32601, "method not found")


def serve(deps=None, stdin=None, stdout=None) -> int:
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    deps = deps or C.Deps.default()
    for line in stdin:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            reply = _error(None, -32700, "parse error")
        else:
            reply = handle(msg, deps)
        if reply is not None:
            # json.dumps escapes newlines; ASCII output avoids console encoding problems
            stdout.write(json.dumps(reply).encode("ascii") + b"\n")
            stdout.flush()
    return 0
