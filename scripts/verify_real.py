#!/usr/bin/env python3
"""Read-only end-to-end checks against the live machine. Prints only names, booleans and counts."""
import re
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugin" / "lib"))
from tmux_sessions import collect as C, procs  # noqa: E402
from tmux_sessions.logs import parse as LP, query as Q, source as S  # noqa: E402
from tmux_sessions.logs.model import Stats  # noqa: E402
from tmux_sessions.redact import count_matches, shannon_entropy  # noqa: E402
from tmux_sessions.render import render_table  # noqa: E402


def main():
    deps = C.Deps.default()
    t = time.time()
    infos = C.collect(deps=deps)
    dt = time.time() - t
    names = subprocess.run(["tmux", "ls", "-F", "#{session_name}"], capture_output=True, text=True).stdout.split()
    in_tmux = {i.name for i in infos if i.source == "tmux"}
    print(f"[listing] tmux ls={len(names)} listed={len(in_tmux)} outside tmux={len(infos) - len(in_tmux)} time={dt:.2f}s")
    print("[listing] missing:", sorted(set(names) - in_tmux), "extra:", sorted(in_tmux - set(names)))
    # independent RC check: walk the process tree from pane pid, tokenized cmdline before '--'
    mism = 0
    for i in infos:
        if not i.pane or not i.claude:
            continue
        pid = procs.find_claude_descendant(i.pane.pid, deps.proc)
        argv = procs.cmdline(pid, deps.proc) if pid else []
        indep = False
        for tok in argv:
            if tok == "--":
                break
            if tok == "--remote-control" or tok.startswith("--remote-control="):
                indep = True
        if indep != i.claude.rc:
            mism += 1
        print(f"[rc] {i.name} json={i.claude.rc} indep={indep}")
    print(f"[rc] mismatches={mism}")
    print("[states]", {k: sum(1 for i in infos if i.state == k) for k in ("active", "waiting", "idle", "unknown", "no-claude")})
    # L1/L2/L4
    raw_tot, fin_tot = {}, {}
    kinds_all, unknown_all = {}, {}
    for i in infos:
        src = S.resolve_source(i, deps)
        size = os.path.getsize(src.path) if src.path else 0
        print(f"[source] {i.name} {src.kind} {size}")
        if not src.path:
            continue
        st = Stats()
        evs = Q.tail_events(src.path, 2000, Q.Filter(everything=True, thinking=True, meta=True, tools_mode="expanded"), st)
        for e in evs:
            kinds_all[e.kind] = kinds_all.get(e.kind, 0) + 1
        for k, v in st.unknown.items():
            unknown_all[k] = unknown_all.get(k, 0) + v
        # (a) raw: re-parse records w/o redaction by counting in raw file tail; (b) final output
        final = "\n".join((e.text or "") + "\n" + (e.detail or "") for e in evs)
        with open(src.path, "rb") as f:
            f.seek(max(0, size - 4 * 1024 * 1024))
            raw = f.read().decode("utf-8", "replace")
        for k, v in count_matches(raw).items():
            raw_tot[k] = raw_tot.get(k, 0) + v
        for k, v in count_matches(final).items():
            fin_tot[k] = fin_tot.get(k, 0) + v
    print("[events]", kinds_all, "unknown:", unknown_all)
    for k in raw_tot:
        print(f"[redaction] {k} raw={raw_tot[k]} final={fin_tot.get(k, 0)}")
    print("[redaction] final total =", sum(fin_tot.values()))
    synthetic_check()


def synthetic_check() -> None:
    """Known synthetic secrets through summary/detail/NDJSON; asserts absence (regex counts miss residue)."""
    import json
    from tmux_sessions.logs.parse import parse_record
    secs = ["Sup3rS3cretX9", "Hunter2xyzQ", "NestedVal12345"]
    inp = {"command": 'PGPASSWORD="' + secs[0] + '" psql -c \'{"password":"' + secs[1] + '"}\'', "env": {"API_KEY": secs[2]}}
    rec = {"type": "assistant", "timestamp": "2026-01-01T00:00:00Z", "message": {"id": "m", "content": [
        {"type": "tool_use", "id": "t", "name": "Bash", "input": inp}]}}
    ev = parse_record(rec, 0)[0]
    out = "\n".join([ev.text, ev.detail or "", json.dumps(ev.to_json(), ensure_ascii=False)])
    for sec in secs:
        assert sec not in out, "synthetic secret leaked"
    assert not re.search(r"«redacted:[^»]*»[\"']\w", out), "residue after marker"
    print("[synthetic] ok: no synthetic value in summary/detail/NDJSON")


if __name__ == "__main__":
    main()
