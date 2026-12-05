"""Synthetic transcript builders (no real data)."""
import json

TS = "2026-01-01T14:02:{:02d}Z"


def _ts(i):
    return TS.format(i % 60)


def user(text, i=0, **kw):
    return {"type": "user", "timestamp": _ts(i), "message": {"role": "user", "content": text}, **kw}


def assistant_text(text, mid="m1", i=0, model="claude-opus-5-5"):
    return {"type": "assistant", "timestamp": _ts(i), "message": {"id": mid, "role": "assistant", "model": model, "content": [{"type": "text", "text": text}]}}


def assistant_thinking(text, mid="m1", i=0):
    return {"type": "assistant", "timestamp": _ts(i), "message": {"id": mid, "role": "assistant", "content": [{"type": "thinking", "thinking": text}]}}


def tool_use(name, inp, tid, mid="m1", i=0):
    return {"type": "assistant", "timestamp": _ts(i), "message": {"id": mid, "role": "assistant", "model": "claude-opus-5-5", "content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}}


def tool_result(tid, content, is_error=None, i=0):
    b = {"type": "tool_result", "tool_use_id": tid, "content": content}
    if is_error is not None:
        b["is_error"] = is_error
    return {"type": "user", "timestamp": _ts(i), "message": {"role": "user", "content": [b]}}


def system(subtype, i=0, **kw):
    return {"type": "system", "subtype": subtype, "timestamp": _ts(i), **kw}


def dump(path, recs, partial_tail=None):
    with open(path, "wb") as f:
        for r in recs:
            f.write((json.dumps(r, ensure_ascii=False) if not isinstance(r, bytes) else r.decode()).encode() + b"\n")
        if partial_tail:
            f.write(partial_tail)
    return path
