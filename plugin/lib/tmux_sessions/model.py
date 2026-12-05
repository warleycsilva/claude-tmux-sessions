"""Data model and JSON contract (camelCase) for tmux-sessions."""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any, Optional

SCHEMA_VERSION = 1


@dataclass
class PaneInfo:
    id: str
    pid: int
    cwd: str
    command: str


@dataclass
class ClaudeInfo:
    pid: int
    session_id: str
    name: Optional[str]
    status: Optional[str]
    status_updated_at: Optional[int]
    etime_sec: Optional[int]
    rc: bool
    rc_known: bool = True


@dataclass
class StatusFile:
    name: str
    mtime: int
    first_line: Optional[str] = None


@dataclass
class TranscriptRef:
    path: str
    size_bytes: int
    mtime: int


@dataclass
class SessionInfo:
    name: str
    created_at: int
    activity_at: int
    attached: bool
    pane: Optional[PaneInfo]
    claude: Optional[ClaudeInfo]
    state: str
    state_detail: Optional[str]
    summary: str
    run_dir: Optional[str] = None
    start_script: Optional[str] = None
    task_file: Optional[str] = None
    status_files: list = field(default_factory=list)
    branch: Optional[str] = None
    transcript: Optional[TranscriptRef] = None
    screen_tail: Optional[list] = None
    cwd: Optional[str] = None
    last_activity: int = 0
    # added in schemaVersion 1
    source: str = "tmux"  # tmux | registry
    reason: str = "unknown"
    reason_source: str = "none"
    pending_tools: list = field(default_factory=list)
    queued_prompts: Optional[int] = None
    duration_sec: Optional[int] = None
    duration_source: Optional[str] = None
    idle_sec: Optional[int] = None
    cost: Optional[dict] = None
    context: Optional[dict] = None
    subagents: Optional[dict] = None
    branch_source: Optional[str] = None  # git | transcript
    files: list = field(default_factory=list)
    files_total: int = 0


def _camel(key: str) -> str:
    head, *rest = key.split("_")
    return head + "".join(p.capitalize() for p in rest)


def to_json(obj: Any) -> Any:
    """Recursively convert dataclasses to camelCase dicts (None-valued screenTail is omitted)."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        out = {}
        for f in dataclasses.fields(obj):
            v = getattr(obj, f.name)
            if f.name == "screen_tail" and v is None:
                continue
            out[_camel(f.name)] = to_json(v)
        return out
    if isinstance(obj, (list, tuple)):
        return [to_json(x) for x in obj]
    if isinstance(obj, dict):
        return {k: to_json(v) for k, v in obj.items()}
    return obj
