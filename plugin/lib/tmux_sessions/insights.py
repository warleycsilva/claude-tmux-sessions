"""Facts derived from a scan: cost, subagents, context usage, reason, durations."""
from __future__ import annotations

import os
from typing import Optional

from . import pricing
from .redact import redact
from .transcript import Scan

RUNNING_WINDOW = 120  # seconds since the last write for a child transcript to count as running
AGENTS_LISTED = 20


def _cut(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


def _model_row(rows: dict, model: str) -> dict:
    return rows.setdefault(model, {"inputTokens": 0, "outputTokens": 0, "cacheReadInputTokens": 0,
                                   "cacheCreationInputTokens": 0, "costUsd": 0.0, "estimated": False})


def _add_estimate(rows: dict, message) -> tuple[float, bool]:
    """Add one message to a per-model table. Returns (usd, price known)."""
    model = pricing.normalize(message.model) or "unknown"
    row = _model_row(rows, model)
    t = pricing.tokens(message.usage)
    row["inputTokens"] += t["input"]
    row["outputTokens"] += t["output"]
    row["cacheReadInputTokens"] += t["cacheRead"]
    row["cacheCreationInputTokens"] += t["cacheWrite"]
    row["estimated"] = True
    usd = pricing.estimate(model, message.usage)
    if usd is None:
        return 0.0, False
    row["costUsd"] += usd
    return usd, True


def _recorded_rows(state: dict) -> dict:
    rows: dict = {}
    usage = state.get("modelUsage") if isinstance(state.get("modelUsage"), dict) else {}
    for name, u in usage.items():
        if not isinstance(u, dict):
            continue
        row = _model_row(rows, pricing.normalize(name))
        for key in ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens"):
            row[key] += u.get(key) if isinstance(u.get(key), int) else 0
        row["costUsd"] += u.get("costUSD") if isinstance(u.get("costUSD"), (int, float)) else 0.0
    return rows


def cost(s: Scan, children: list) -> Optional[dict]:
    """Session cost. The recorded cost-state total is used as is: it already covers the subagents
    that ran before it. Estimates are added only for usage the record does not cover."""
    child_messages = [m for c in children for m in c.messages.values()]
    everything = list(s.messages.values()) + child_messages
    state = s.cost_state
    if state is None and not everything:
        return None
    incomplete = False
    rows = _recorded_rows(state) if state else {}
    recorded_models = set(rows)
    recorded = float(state["totalCostUSD"]) if state else None
    if state:
        incomplete = bool(state.get("hasUnknownModelCost"))
        missing = [m for m in s.messages.values() if m.after_cost]
        # a child model that the record never mentions was not covered by it
        missing += [m for m in child_messages
                    if m.after_cost or pricing.normalize(m.model) not in recorded_models]
    else:
        missing = everything
    extra = 0.0
    for m in missing:
        usd, known = _add_estimate(rows, m)
        extra += usd
        incomplete = incomplete or not known
    sub_rows: dict = {}
    sub_usd, sub_known = 0.0, True
    for m in child_messages:
        usd, known = _add_estimate(sub_rows, m)
        sub_usd += usd
        sub_known = sub_known and known
    for table in (rows, sub_rows):
        for row in table.values():
            row["costUsd"] = round(row["costUsd"], 6)
    source = "estimate" if state is None else ("cost-state+estimate" if missing else "cost-state")
    total = (recorded or 0.0) + extra
    if state is None and incomplete and not extra:
        total = None  # nothing could be priced
    return {
        "usd": None if total is None else round(total, 6),
        "estimated": state is None or bool(missing),
        "incomplete": incomplete,
        "source": source,
        "recordedUsd": None if recorded is None else round(recorded, 6),
        "estimatedExtraUsd": round(extra, 6),
        "models": rows,
        "subagents": {
            "transcripts": len(children),
            "estimatedUsd": round(sub_usd, 6) if sub_known or sub_usd else (None if child_messages else 0.0),
            "estimated": True,
            "includedInTotal": True,
            "models": sub_rows,
        },
    }


def _agent_state(call, child, alive: bool, pending: set, now: float) -> str:
    if call is not None:
        if call.notified:
            return {"completed": "completed", "failed": "failed", "killed": "failed", "stopped": "failed"}.get(call.notified, "unknown")
        if call.result in ("completed", "failed"):
            return call.result
    recent = alive and child is not None and now - child.mtime <= RUNNING_WINDOW
    if call is not None and call.result is None:
        # without a child transcript the call may not have started (it can be awaiting approval)
        return "running" if alive and child is not None and call.tool_id in pending else "unknown"
    if call is not None:  # async_launched without a completion notice
        return "running" if recent else "async_launched"
    return "running" if recent else "unknown"


def subagents(s: Scan, children: list, alive: bool, now: float) -> dict:
    by_tool = {c.tool_id: c for c in children if c.tool_id}
    by_id = {c.agent_id: c for c in children}
    used = set()
    items = []

    def item(call, child):
        desc = (call.description if call else "") or (child.description if child else "")
        kind = (call.agent_type if call else None) or (child.agent_type if child else None)
        total = 0
        for m in (child.messages.values() if child else ()):
            t = pricing.tokens(m.usage)
            total += t["input"] + t["output"] + t["cacheRead"] + t["cacheWrite"]
        return {
            "id": (child.agent_id if child else None) or (call.agent_id if call else None),
            "type": redact(str(kind)) if kind else None,
            "description": _cut(redact(desc.replace("\n", " ")), 80),
            "state": _agent_state(call, child, alive, set(s.pending), now),
            "result": call.result if call else None,
            "background": bool(call and call.background),
            "lastWriteAt": int(child.mtime) if child else None,
            "tokens": total if child else None,
        }

    for tool_id, call in s.agents.items():
        child = by_tool.get(tool_id) or by_id.get(call.agent_id)
        if child:
            used.add(child.agent_id)
        items.append(item(call, child))
    items += [item(None, c) for c in children if c.agent_id not in used]
    count = lambda state: sum(1 for i in items if i["state"] == state)
    order = {"running": 0, "async_launched": 1}
    shown = sorted(items, key=lambda i: (order.get(i["state"], 2), -(i["lastWriteAt"] or 0)))[:AGENTS_LISTED]
    return {"total": len(items), "running": count("running"), "completed": count("completed"),
            "failed": count("failed"), "asyncLaunched": count("async_launched"), "unknown": count("unknown"),
            "items": shown}


def context(s: Scan) -> Optional[dict]:
    """Approximation from the token counts of the newest model message."""
    if not s.context:
        return None
    model, usage = s.context
    t = pricing.tokens(usage)
    used = t["input"] + t["output"] + t["cacheRead"] + t["cacheWrite"]
    if not used:
        return None
    try:
        window = int(os.environ.get("TMUX_SESSIONS_CONTEXT_WINDOW", ""))
    except ValueError:
        window = 0
    window = window if window > 0 else pricing.context_window(model)
    percent = min(100.0, round(used * 100 / window, 1)) if window else None
    return {"approximate": True, "tokens": used, "assumedWindow": window, "percent": percent,
            "model": pricing.normalize(model) or None}


# Registry `waitingFor` values. They come from the registry file, not from the transcript.
REGISTRY_WAITING = {
    "permission prompt": "permission prompt (reported by registry)",
    "sandbox request": "sandbox permission request (reported by registry)",
    "worker request": "worker permission request (reported by registry)",
    "goal proposal": "goal proposal waiting for an answer",
    "input needed": "waiting for input",
    "dialog open": "dialog open (reported by registry)",
}
QUESTION_TOOLS = {"AskUserQuestion": "question waiting for your answer", "ExitPlanMode": "plan waiting for approval"}


def reason(state: str, detail: Optional[str], status: Optional[str], waiting_for: Optional[str],
           screen_dialog: Optional[str], screen_busy: bool, pending: list, queued: int) -> tuple[str, str]:
    """(reason, source). Anything that cannot be told apart is reported as unknown."""
    if state == "no-claude":
        return "no Claude process", "process"
    if state == "waiting":
        if screen_dialog == "permission":
            return "permission prompt on screen", "screen"
        if screen_dialog:
            return f"dialog on screen: {_cut(redact(screen_dialog), 40)}", "screen"
        if waiting_for in REGISTRY_WAITING:
            return REGISTRY_WAITING[waiting_for], "registry"
        for tool, text in QUESTION_TOOLS.items():
            if tool in pending:
                return text, "registry+transcript"
        return "unknown", "none"
    if state == "active":
        source = "registry" if status == "busy" else "screen"
        if pending:
            names = list(dict.fromkeys(redact(n) for n in pending))
            if all(n in ("Agent", "Task") for n in names):
                text = "running subagent" if len(pending) == 1 else f"running {len(pending)} subagents"
            elif len(names) == 1:
                text = f"running tool {names[0]}"
            else:
                text = "running tools " + ", ".join(names[:4])
            return text, f"{source}+transcript"
        return "working, no tool call pending", source
    if state == "idle":
        source = "registry" if status == "idle" else "screen"
        if detail and detail.startswith("draft"):
            return "waiting for input (unsent draft on screen)", "screen"
        if queued:
            return f"idle with {queued} queued prompt{'s' if queued != 1 else ''}", f"{source}+transcript"
        return "waiting for input", source
    return "unknown", "none"
