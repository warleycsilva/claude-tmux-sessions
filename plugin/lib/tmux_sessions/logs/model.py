"""LogEvent model for conversation logs."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class LogEvent:
    seq: int
    ts: str
    kind: str  # user|assistant|system|meta|thinking|tool_call|tool_result
    text: str
    sub: Optional[str] = None
    tool: Optional[str] = None
    tool_id: Optional[str] = None
    is_error: Optional[bool] = None
    msg_id: Optional[str] = None
    model: Optional[str] = None
    extra_lines: int = 0
    detail: Optional[str] = None  # expanded tool input (redacted)

    def to_json(self) -> dict:
        return {
            "type": "event", "seq": self.seq, "ts": self.ts, "kind": self.kind, "text": self.text,
            "sub": self.sub, "tool": self.tool, "toolId": self.tool_id, "isError": self.is_error,
            "msgId": self.msg_id, "model": self.model, "extraLines": self.extra_lines, "detail": self.detail,
        }


@dataclass
class Marker:
    text: str


@dataclass
class HugeLine:
    size: int


@dataclass
class Stats:
    huge: int = 0
    huge_bytes: int = 0
    unknown: Counter = field(default_factory=Counter)
    invalid: int = 0
