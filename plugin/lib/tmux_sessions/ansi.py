"""Tiny ANSI helper: truecolor when COLORTERM says so, else 256-color."""
from __future__ import annotations

import os
from typing import Mapping, Optional

# Okabe-Ito palette (hex, 256-color fallback)
PALETTE = {
    "active": ("#009E73", 36), "waiting": ("#E69F00", 214), "idle": ("#999999", 245),
    "no-claude": ("#D55E00", 166), "unknown": ("#CC79A7", 175), "rc": ("#56B4E9", 74), "user": ("#0072B2", 32),
    "assistant": ("#009E73", 36), "system": ("#E69F00", 214), "tool": ("#8A8A8A", 245),
    "error": ("#D55E00", 166), "dim": ("#6C6C6C", 242),
}


def use_color(flag: str, stream, env: Optional[Mapping] = None) -> bool:
    env = os.environ if env is None else env
    if flag == "never" or env.get("NO_COLOR"):
        return False
    if flag == "always":
        return True
    return bool(getattr(stream, "isatty", lambda: False)())


class Paint:
    def __init__(self, enabled: bool, env: Optional[Mapping] = None):
        env = os.environ if env is None else env
        self.enabled = enabled
        self.true = env.get("COLORTERM", "") in ("truecolor", "24bit")

    def fg(self, key: str, text: str, bold=False, dim=False, italic=False) -> str:
        if not self.enabled or not text:
            return text
        hexv, c256 = PALETTE[key]
        if self.true:
            r, g, b = (int(hexv[i:i + 2], 16) for i in (1, 3, 5))
            code = f"38;2;{r};{g};{b}"
        else:
            code = f"38;5;{c256}"
        pre = ("1;" if bold else "") + ("2;" if dim else "") + ("3;" if italic else "")
        return f"\x1b[{pre}{code}m{text}\x1b[0m"

    def inv(self, key: str, text: str) -> str:
        """White bold text on the palette color."""
        if not self.enabled:
            return text
        hexv, c256 = PALETTE[key]
        bg = "48;2;%d;%d;%d" % tuple(int(hexv[i:i + 2], 16) for i in (1, 3, 5)) if self.true else f"48;5;{c256}"
        return f"\x1b[1;97;{bg}m{text}\x1b[0m"

    def dim(self, text: str) -> str:
        return f"\x1b[2m{text}\x1b[0m" if self.enabled and text else text

    def bold(self, text: str) -> str:
        return f"\x1b[1m{text}\x1b[0m" if self.enabled and text else text

    def underline(self, text: str) -> str:
        return f"\x1b[4m{text}\x1b[0m" if self.enabled and text else text
