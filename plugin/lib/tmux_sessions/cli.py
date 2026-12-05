"""tmux-sessions CLI: list | show | logs (read-only)."""
from __future__ import annotations

import argparse
import difflib
import json
import shutil
import sys
from datetime import datetime, timezone

from . import collect as C
from .model import to_json
from .render import render_detail, render_table, use_color
from .tmux import TmuxUnavailable

SUBS = {"list", "show", "logs"}


def _common(sp):
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--color", choices=["auto", "always", "never"], default="auto")


def build_parser():
    ap = argparse.ArgumentParser(prog="tmux-sessions", description="Claude tmux sessions (read-only)", allow_abbrev=False,
                                 epilog="TMUX_SESSIONS_RUN_ROOTS: colon-separated directories searched for start*.sh run scripts (default: ~/projects).")
    sub = ap.add_subparsers(dest="cmd")
    a = sub.add_parser("list", allow_abbrev=False); a.add_argument("filter", nargs="?"); _common(a)
    b = sub.add_parser("show", allow_abbrev=False); b.add_argument("name"); _common(b)
    from .logs.cli import add_logs_args
    add_logs_args(sub.add_parser("logs", allow_abbrev=False))
    return ap


def _width(out):
    try:
        return shutil.get_terminal_size((100, 24)).columns if getattr(out, "isatty", lambda: False)() else 120
    except OSError:
        return 100


def main(argv=None, deps=None, out=None, err=None) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in SUBS and not argv[0].startswith("-"):
        # shortcut: NAME (exact) -> show, otherwise filter list
        try:
            exact = C.collect_one(argv[0], deps) is not None
        except TmuxUnavailable:
            exact = False
        argv = (["show"] if exact else ["list"]) + argv
    args = build_parser().parse_args(argv)
    if args.cmd is None:
        args = build_parser().parse_args(["list"])
    try:
        if args.cmd == "list":
            infos = C.collect(args.filter, deps)
            if args.json:
                print(json.dumps({"generatedAt": datetime.now(timezone.utc).isoformat(), "sessions": to_json(infos)}, ensure_ascii=False), file=out)
            else:
                print(render_table(infos, use_color(args.color, out), _width(out)), file=out)
            return 0
        if args.cmd == "show":
            info = C.collect_one(args.name, deps)
            if info is None:
                return _unknown(args.name, deps, err)
            if args.json:
                print(json.dumps(to_json(info), ensure_ascii=False), file=out)
            else:
                print(render_detail(info, use_color(args.color, out), _width(out)), file=out)
            return 0
        if args.cmd == "logs":
            from .logs.cli import run_logs
            return run_logs(args, deps, out, err)
    except TmuxUnavailable as e:
        print(f"tmux unavailable: {e}", file=err)
        return 3
    return 0


def _unknown(name, deps, err) -> int:
    names = [s.name for s in (deps or C.Deps.default()).tmux.list_sessions()]
    close = difflib.get_close_matches(name, names, n=3, cutoff=0.4) or [n for n in names if name.lower() in n.lower()][:3]
    msg = f'session "{name}" not found'
    if close:
        msg += "; similar: " + ", ".join(close)
    print(msg, file=err)
    return 2
