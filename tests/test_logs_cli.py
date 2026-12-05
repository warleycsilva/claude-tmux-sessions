import io
import json

from logfix import *  # noqa
from test_collect import world
from tmux_sessions.cli import main
from tmux_sessions.logs.source import slug


def setup(tmp_path):
    d = world(tmp_path, [{"name": "alpha", "pane_id": "%1", "status": "idle", "screen": "idle"}])
    pdir = tmp_path / "home" / "projects" / slug("/home/user/projects/demo")
    pdir.mkdir(parents=True)
    dump(pdir / "sid0.jsonl", [user("héllo", 1), assistant_text("token=" + "abcdef123456 answer", "m1", 2), tool_use("Bash", {"command": "PGPASSWORD=" + "abc12345" + " psql"}, "tid000001", "m1", 3), tool_result("tid000001", "ok", None, 4)])
    return d


def run(argv, d):
    out, err = io.StringIO(), io.StringIO()
    rc = main(argv, deps=d, out=out, err=err)
    return rc, out.getvalue(), err.getvalue()


def test_logs_text(tmp_path):
    rc, out, _ = run(["logs", "alpha", "--color", "never", "--no-pager"], setup(tmp_path))
    assert rc == 0 and "[YOU]" in out and "héllo" in out and "⚙ Bash" in out


def test_logs_json_ndjson_is_redacted(tmp_path):
    rc, out, _ = run(["logs", "alpha", "--json"], setup(tmp_path))
    lines = [json.loads(l) for l in out.splitlines()]
    assert lines[0]["type"] == "header" and lines[-1]["type"] == "footer"
    assert "abcdef123456" not in out and "abc12345" not in out
    assert any(l.get("kind") == "tool_call" for l in lines)


def test_logs_unknown_session(tmp_path):
    assert run(["logs", "nope"], setup(tmp_path))[0] == 2


def test_logs_screen_fallback(tmp_path):
    d = world(tmp_path, [{"name": "alpha", "pane_id": "%1", "status": "idle", "screen": "idle"}])
    rc, out, _ = run(["logs", "alpha", "--color", "never"], d)
    assert rc == 0 and "no transcript" in out
