import json

from tmux_sessions.redact import redact, shannon_entropy

X = "x"


def has(out, kind):
    return f"«redacted:{kind}»" in out


def test_redacts_private_key():
    s = "-----BEGIN " + "RSA PRIVATE KEY-----\nabc\n-----END RSA " + "PRIVATE KEY-----"
    assert has(redact(s), "private-key") and "abc" not in redact(s)


def test_redacts_anthropic():
    t = "sk-ant-" + X * 24
    assert has(redact("k " + t), "anthropic") and t not in redact(t)


def test_redacts_openai():
    t = "sk-" + "proj-" + "A1" * 15
    assert has(redact(t), "openai")


def test_redacts_github():
    t = "gh" + "p_" + "A" * 36
    assert has(redact(t), "github")
    assert has(redact("github" + "_pat_" + "B" * 45), "github")


def test_redacts_aws():
    assert has(redact("AKIA" + "A" * 16), "aws")
    out = redact("aws_secret_access_key = " + "Z" * 30)
    assert out.startswith("aws_secret_access_key = ") and has(out, "aws")


def test_redacts_google():
    assert has(redact("AIza" + "a" * 35), "google")


def test_redacts_slack():
    assert has(redact("xox" + "b-" + "1234567890-abc"), "slack")


def test_redacts_jwt():
    t = "eyJ" + "a" * 10 + "." + "b" * 10 + "." + "c" * 10
    assert has(redact(t), "jwt")


def test_redacts_bearer():
    out = redact("Authorization: Bearer " + "tok" * 5)
    assert out.startswith("Authorization: Bearer ") and has(out, "bearer")


def test_redacts_url_credential():
    out = redact("postgres://user:" + "hunter22" + "@host:5432/db")
    assert "hunter22" not in out and out.startswith("postgres://user:") and out.endswith("@host:5432/db")


def test_redacts_conn_string():
    out = redact("Host=a;Password=" + "s3cr3tvalue" + ";Port=1")
    assert "s3cr3tvalue" not in out and "Password=" in out


def test_redacts_env_secret():
    out = redact("PGPASSWORD=" + "abc12345" + " psql -h x")
    assert "abc12345" not in out and out.startswith("PGPASSWORD=")


def test_redacts_generic():
    out = redact("senha: " + "agoodsecretvalue")
    assert "agoodsecretvalue" not in out and out.startswith("senha: ")


def test_redacts_high_entropy():
    tok = "aZ9" + "kQ2xLm8Rt5Vw3Yp7Nb4Hc6Jd1Fg0Se"  # 33 chars, mixed
    out = redact("my key is " + tok)
    assert tok not in out and has(out, "high-entropy")


def test_idempotent():
    s = "PGPASSWORD=" + "abc12345" + " postgres://u:" + "pw123456" + "@h/d"
    once = redact(s)
    assert redact(once) == once


def test_keeps_key_name():
    assert redact("API_KEY=" + "abcdef123456").startswith("API_KEY=")


def test_tool_summary_is_redacted():
    from tmux_sessions.logs.parse import tool_summary
    out = tool_summary("Bash", {"command": "PGPASSWORD=" + "abc12345" + " psql"})
    assert "abc12345" not in out


def test_json_output_is_redacted():
    from tmux_sessions.logs.parse import parse_record
    rec = {"type": "assistant", "timestamp": "2026-01-01T00:00:00Z", "message": {"id": "m", "role": "assistant", "content": [{"type": "text", "text": "token=" + "abcdef123456"}]}}
    ev = parse_record(rec, 0)
    assert "abcdef123456" not in json.dumps([e.to_json() for e in ev])


def test_no_false_positive_on_git_sha():
    sha = "9fceb02d0ae598e95dc970b74767f19372d61af8"
    assert redact("commit " + sha) == "commit " + sha


def test_entropy_fn():
    assert shannon_entropy("aaaa") == 0


# --- synthetic known values (never real secrets) -------------------------------------------

def _ev_tool(cmd=None, inp=None):
    from tmux_sessions.logs.parse import parse_record
    inp = inp if inp is not None else {"command": cmd}
    rec = {"type": "assistant", "timestamp": "2026-01-01T00:00:00Z", "message": {"id": "m", "role": "assistant", "content": [
        {"type": "tool_use", "id": "t1", "name": "Bash", "input": inp}]}}
    return parse_record(rec, 0)[0]


def _all_outputs(ev):
    return "\n".join([ev.text or "", ev.detail or "", json.dumps(ev.to_json(), ensure_ascii=False)])


def test_h1_quoted_env_in_detail_and_ndjson():
    sec = "Sup3rS3cretX9"
    ev = _ev_tool('PGPASSWORD="' + sec + '" psql -h 10.0.0.1')
    out = _all_outputs(ev)
    assert sec not in out
    assert "«redacted:" + '"' + sec not in out


def test_h1_json_body_inside_command():
    sec = "Hunter2xyzQ"
    ev = _ev_tool("curl -d '{\"password\":\"" + sec + "\",\"user\":\"u\"}' http://x/")
    assert sec not in _all_outputs(ev)


def test_h1_secret_key_in_input_dict_and_nested():
    sec = "NestedVal12345"
    ev = _ev_tool(inp={"command": "echo", "env": {"API_KEY": sec}, "items": [{"token": sec}]})
    assert sec not in _all_outputs(ev)


def test_h1_write_content_with_json():
    sec = "WriteSecret987"
    ev = _ev_tool(inp={"file_path": "/x/a.json", "content": '{\n  "password": "' + sec + '"\n}'})
    assert sec not in _all_outputs(ev)


def test_redacts_json_key():
    for raw, sec in [('{"password": "Hunter2!xyz"}', "Hunter2!xyz"), ('"api_key": "abcd1234efgh"', "abcd1234efgh"),
                     ('{\\"password\\": \\"Esc4pedVal1\\"}', "Esc4pedVal1"), ("'token': 'tok123456x'", "tok123456x")]:
        out = redact(raw)
        assert sec not in out, raw
        assert redact(out) == out


def test_m2_summary_cut_does_not_expose_token_prefix():
    tok = "ghp_" + "Ab1Cd2Ef3Gh4Ij5Kl6Mn7Op8Qr9St0Uv1Wx"
    cmd = "x" * 70 + " --user u:" + tok
    out = _ev_tool(cmd).text
    for n in range(5, len(tok) + 1):
        assert tok[:n] not in out
    assert "Ab1Cd2" not in out


def test_l1_private_key_across_lines_and_unterminated():
    body = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"
    full = "-----BEGIN PRIVATE KEY-----\n" + body + "\n-----END PRIVATE KEY-----"
    assert body not in redact("$ cat k\n" + full + "\n$ ")
    assert body not in redact("$ cat k\n-----BEGIN RSA PRIVATE KEY-----\n" + body + "\nmore")


def test_l1_screen_capture_redacted_whole():
    from tmux_sessions.logs.parse import redact as _r  # same function used by collect/logs cli
    body = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"
    screen = "-----BEGIN OPENSSH PRIVATE KEY-----\n" + body + "\n"
    assert body not in "\n".join(l for l in _r(screen).splitlines())
