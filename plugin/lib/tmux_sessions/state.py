"""State classification from registry status + visible screen."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

SHELLS = {"zsh", "bash", "sh", "fish", "dash"}


@dataclass
class SessionState:
    state: str
    detail: Optional[str] = None


def _lines(screen: str) -> list[str]:
    return [l.rstrip() for l in screen.splitlines() if l.strip()]


def _dialog_name(lines: list[str]) -> Optional[str]:
    """Title line after the last ▔ border, or 'permission' for permission prompts."""
    last = None
    for i, l in enumerate(lines):
        if "▔▔▔" in l:
            last = i
    if last is None:
        return None
    body = lines[last + 1:]
    if any("Do you want" in l for l in body):
        return "permission"
    return body[0].strip() if body else "dialog"


def _draft(lines: list[str]) -> bool:
    # prompt line between two ─── borders, with non-empty text
    for i, l in enumerate(lines):
        if l.startswith("❯") and 0 < i < len(lines) - 1:
            if "───" in lines[i - 1] and "───" in lines[i + 1]:
                if l[1:].strip():
                    return True
    return False


def screen_dialog(status: Optional[str], screen: str) -> Optional[str]:
    """Name of a dialog that is actually visible on the screen right now, else None."""
    lines = _lines(screen)
    name = _dialog_name(lines)
    if not name:
        return None
    footer = "\n".join(lines[-4:])
    if status == "waiting" or "Enter to continue" in footer or "Esc to cancel" in footer:
        return name
    return None


def screen_busy(screen: str) -> bool:
    return any("esc to interrupt" in l for l in _lines(screen)[-4:])


def classify_registry(status: Optional[str], waiting_for: Optional[str]) -> SessionState:
    """State of a session without a tmux screen: only the registry is available."""
    if status == "busy":
        return SessionState("active")
    if status == "waiting":
        return SessionState("waiting", waiting_for)
    if status == "idle":
        return SessionState("idle")
    return SessionState("unknown")


def classify(status: Optional[str], screen: str, pane_command: str, has_claude: bool = True) -> SessionState:
    lines = _lines(screen)
    if not has_claude:
        return SessionState("no-claude", pane_command or None)
    footer = lines[-4:]
    busy_screen = any("esc to interrupt" in l for l in footer)
    if status == "waiting":
        return SessionState("waiting", _dialog_name(lines) or "dialog")
    if busy_screen:
        return SessionState("active", None)
    if status == "busy":
        return SessionState("active", None)
    dlg = _dialog_name(lines)
    if dlg and ("Enter to continue" in "\n".join(footer) or "Esc to cancel" in "\n".join(footer)):
        return SessionState("waiting", dlg)
    if _draft(lines):
        return SessionState("idle", "draft in prompt")
    return SessionState("idle", None)
