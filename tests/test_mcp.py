"""Optional read-only MCP server over stdio."""
import io
import json

import pytest

from tmux_sessions import mcp
from tmux_sessions.cli import build_parser
from v02fix import call, core_deps, cost_state, msg, prompt, usage

SECRET = "abc12345xyz"


def deps(monkeypatch, tmp_path):
    recs = [prompt(f"read /home/user/project/src/main.py PGPASSWORD={SECRET} and C:\\Users\\user\\project\\a.txt"),
            msg("m", usage(10, 10), [call("t", "Read", {"file_path": "/home/user/project/src/main.py"})]),
            cost_state(1.25, {"claude-opus-5-5": 1.25})]
    return core_deps(monkeypatch, tmp_path, [(101, {"messagingSocketPath": "/tmp/x/demo.sock"}, recs)])


def rpc(d, *messages):
    data = b"".join((m if isinstance(m, bytes) else json.dumps(m).encode()) + b"\n" for m in messages)
    out = io.BytesIO()
    assert mcp.serve(d, io.BytesIO(data), out) == 0
    return [json.loads(l) for l in out.getvalue().splitlines()]


def req(i, method, **params):
    return {"jsonrpc": "2.0", "id": i, "method": method, "params": params}


def tool(d, tool_name, /, **args):
    return rpc(d, req(1, "tools/call", name=tool_name, arguments=args))[0]["result"]


def test_handshake_and_tool_list(monkeypatch, tmp_path):
    d = deps(monkeypatch, tmp_path)
    r = rpc(d, req(1, "initialize", protocolVersion="2025-06-18"), {"jsonrpc": "2.0", "method": "notifications/initialized"},
            req(2, "tools/list"), req(3, "ping"))
    assert [x["id"] for x in r] == [1, 2, 3] and r[0]["result"]["protocolVersion"] == "2025-06-18"
    tools = r[1]["result"]["tools"]
    assert sorted(t["name"] for t in tools) == ["get_cost", "get_logs", "get_session", "list_sessions"]
    assert all(t["annotations"]["readOnlyHint"] for t in tools)


def test_unknown_protocol_version_gets_latest(monkeypatch, tmp_path):
    r = rpc(deps(monkeypatch, tmp_path), req(1, "initialize", protocolVersion="1999-01-01"))[0]
    assert r["result"]["protocolVersion"] == mcp.PROTOCOLS[0]


@pytest.mark.parametrize("name,args", [("list_sessions", {}), ("get_session", {"name": "demo-101"}),
                                       ("get_logs", {"name": "demo-101"}), ("get_cost", {}), ("get_cost", {"name": "demo-101"})])
def test_results_have_no_paths_secrets_sockets_or_pids(monkeypatch, tmp_path, name, args):
    res = tool(deps(monkeypatch, tmp_path), name, **args)
    text = res["content"][0]["text"]
    assert res["isError"] is False and res["structuredContent"]["schemaVersion"] == 1
    for bad in (SECRET, "/home/user", "C:\\\\Users", "demo.sock", '"pid"', "sid-101", str(tmp_path)):
        assert bad not in text


def test_logs_keep_file_names(monkeypatch, tmp_path):
    text = tool(deps(monkeypatch, tmp_path), "get_logs", name="demo-101", tail=10)["content"][0]["text"]
    assert "main.py" in text and "a.txt" in text


def test_cost_total(monkeypatch, tmp_path):
    data = tool(deps(monkeypatch, tmp_path), "get_cost")["structuredContent"]
    assert data["totalUsd"] == 1.25 and data["estimated"] is False


def test_errors(monkeypatch, tmp_path):
    d = deps(monkeypatch, tmp_path)
    assert tool(d, "get_session", name="nope")["isError"]
    assert tool(d, "get_session")["isError"]
    r = rpc(d, req(1, "tools/call", name="send_keys"), req(2, "resources/list"), b"{bad", b"[]")
    assert [x["error"]["code"] for x in r] == [-32602, -32601, -32700, -32600]


def test_internal_errors_do_not_leak_details(monkeypatch, tmp_path):
    d = deps(monkeypatch, tmp_path)
    def boom():
        raise ValueError("/home/user/secret-place")
    d.now = boom
    res = tool(d, "list_sessions")
    assert res["isError"] and "secret-place" not in res["content"][0]["text"]


@pytest.mark.parametrize("text,expected", [
    ("see /home/user/project/a.py:3", "see a.py:3"), ("~/projects/demo/run.sh", "run.sh"),
    (r"D:\work\demo\b.txt", "b.txt"), ("uds:/tmp/dir/s.sock", "uds:s.sock"), ("file:///home/user/project/c.md", "c.md"),
    ("-I/home/user/include/x.h", "-Ix.h"),
    ("https://example.com/a/b", "https://example.com/a/b"), ("and/or", "and/or"),
])
def test_scrub(text, expected):
    assert mcp.scrub(text) == expected


def test_known_directories_with_spaces_are_shortened():
    known = ("/home/user/My Projects/demo app",)
    assert mcp.scrub("in /home/user/My Projects/demo app/x.py", known) == "in demo app/x.py"
    win = (r"C:\Users\user name\project",)
    assert mcp.scrub(win[0] + r"\x.py", win) == r"project\x.py"


def test_mcp_only_starts_on_explicit_command():
    assert build_parser().parse_args(["mcp"]).cmd == "mcp"
    assert build_parser().parse_args([]).cmd is None
