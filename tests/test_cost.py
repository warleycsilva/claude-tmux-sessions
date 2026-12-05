"""Cost with subagents, message id deduplication, estimates, context usage."""
import pytest

from logfix import dump
from tmux_sessions import insights, pricing, transcript
from v02fix import child, cost_state, msg, prompt, usage

M = "claude-opus-5-5"  # 4 / 20 per MTok, cache read 0.20
H = "claude-haiku-5-5"


def analyse(tmp_path, recs, children=()):
    p = dump(tmp_path / "s.jsonl", recs)
    for aid, rs in children:
        child(p, aid, rs, tool_id="t-" + aid)
    s = transcript.scan(p)
    return s, transcript.subagent_files(p, s.messages, s.cost_state_ts)


def test_usage_is_counted_once_per_message_id(tmp_path):
    u = usage(1000, 500)
    s, k = analyse(tmp_path, [msg("m1", u), msg("m1", u), msg("m1", u)])
    c = insights.cost(s, k)
    assert c["models"][M]["inputTokens"] == 1000 and c["models"][M]["outputTokens"] == 500
    assert c["usd"] == pytest.approx((1000 * 4 + 500 * 20) / 1e6)
    assert c["estimated"] is True and c["source"] == "estimate" and c["recordedUsd"] is None


def test_partial_usage_keeps_the_largest_value(tmp_path):
    s, k = analyse(tmp_path, [msg("m1", usage(10, 1)), msg("m1", usage(10, 900))])
    assert insights.cost(s, k)["models"][M]["outputTokens"] == 900


def test_recorded_total_already_covers_earlier_subagents(tmp_path):
    s, k = analyse(tmp_path, [msg("m1", usage(100, 100)), cost_state(2.5, {M: 2.0, H: 0.5})],
                   [("a1", [msg("s1", usage(1000, 1000), model=H)])])
    c = insights.cost(s, k)
    assert (c["usd"], c["estimated"], c["source"]) == (2.5, False, "cost-state")
    assert c["subagents"]["includedInTotal"] and c["subagents"]["estimatedUsd"] > 0 and c["subagents"]["estimated"]


def test_last_cost_state_wins(tmp_path):
    s, k = analyse(tmp_path, [cost_state(1.0, {M: 1.0}), cost_state(3.0, {M: 3.0})])
    assert insights.cost(s, k)["usd"] == 3.0


def test_usage_after_the_record_is_added_as_estimate(tmp_path):
    s, k = analyse(tmp_path, [msg("m1", usage(100, 100), minute=1), cost_state(1.0, {M: 1.0}), msg("m2", usage(0, 1000), minute=5)],
                   [("a1", [msg("s1", usage(0, 1000), minute=6)])])
    c = insights.cost(s, k)
    assert c["usd"] == pytest.approx(1.0 + 2 * 0.02) and c["estimated"] and c["source"] == "cost-state+estimate"
    assert c["recordedUsd"] == 1.0 and c["estimatedExtraUsd"] == pytest.approx(0.04)


def test_child_model_absent_from_record_is_estimated(tmp_path):
    s, k = analyse(tmp_path, [msg("m1", usage(1, 1)), cost_state(1.0, {M: 1.0})], [("a1", [msg("s1", usage(0, 1_000_000), model=H, minute=0)])])
    c = insights.cost(s, k)
    assert c["usd"] == pytest.approx(1.5) and c["estimated"]


def test_messages_copied_into_a_child_are_not_counted_twice(tmp_path):
    shared = msg("m1", usage(0, 1000))
    s, k = analyse(tmp_path, [shared], [("a1", [shared, msg("s1", usage(0, 1000))])])
    assert insights.cost(s, k)["usd"] == pytest.approx(0.04)


def test_unknown_model_is_incomplete(tmp_path):
    s, k = analyse(tmp_path, [msg("m1", usage(5, 5), model="model-x")])
    c = insights.cost(s, k)
    assert c["usd"] is None and c["incomplete"]


def test_synthetic_messages_and_empty_transcript_have_no_cost(tmp_path):
    s, k = analyse(tmp_path, [prompt("x"), msg("m", usage(1, 1), model="<synthetic>")])
    assert insights.cost(s, k) is None and insights.context(s) is None


def test_price_rules():
    assert pricing.estimate(M, usage(0, 0, 0, 1_000_000, 1_000_000)) == pytest.approx(8.0)
    assert pricing.estimate(M, usage(0, 0, 0, 1_000_000)) == pytest.approx(5.0)
    assert pricing.estimate(H, usage(50_000, 0)) == pytest.approx(0.005)
    assert pricing.estimate(H, usage(200_000, 0)) == pytest.approx(0.10)
    assert pricing.estimate(M, {**usage(1_000_000), "speed": "fast"}) == pytest.approx(8.0)
    assert pricing.estimate("claude-haiku-4-5-20251001", usage(1_000_000)) == pytest.approx(1.0)
    assert pricing.normalize("claude-opus-5-5[1m]") == M


def test_context_uses_the_last_message_and_is_labelled(tmp_path, monkeypatch):
    monkeypatch.delenv("TMUX_SESSIONS_CONTEXT_WINDOW", raising=False)
    s, _ = analyse(tmp_path, [msg("m1", usage(900_000)), msg("m2", usage(1000, 1000, 200_000, 48_000))])
    c = insights.context(s)
    assert c == {"approximate": True, "tokens": 250_000, "assumedWindow": 1_000_000, "percent": 25.0, "model": M}
    monkeypatch.setenv("TMUX_SESSIONS_CONTEXT_WINDOW", "500000")
    assert insights.context(s)["percent"] == 50.0


def test_context_ignores_sidechains_and_resets_on_compaction(tmp_path):
    s, _ = analyse(tmp_path, [msg("m1", usage(1000)), msg("x", usage(999_000), isSidechain=True)])
    assert insights.context(s)["tokens"] == 1000
    s, _ = analyse(tmp_path, [msg("m1", usage(1000)), {"type": "system", "subtype": "compact_boundary"}])
    assert insights.context(s) is None


def test_context_of_unknown_model_has_no_percent(tmp_path, monkeypatch):
    monkeypatch.delenv("TMUX_SESSIONS_CONTEXT_WINDOW", raising=False)
    s, _ = analyse(tmp_path, [msg("m1", usage(1000), model="model-x")])
    assert insights.context(s)["percent"] is None
