"""Dispatcher grounding tests against the synthetic fixture DB (see conftest.py)."""
import pytest

from dispatcher import (
    ask_dispatcher,
    build_llm_prompt,
    fetch_tonight_context,
    recommend_tonight,
    validate_grounding,
)


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    # Keep these tests offline and deterministic even if the shell has a key set.
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_dispatcher_grounds_recommendations_in_gold_table(fixture_db):
    rows = fetch_tonight_context(fixture_db)
    assert len(rows) > 0

    top_lively = max(rows, key=lambda r: r["lively_score"])
    top_chill = max(rows, key=lambda r: r["chill_score"])

    brief = recommend_tonight(fixture_db, mode="both")
    ok, errors = validate_grounding(brief, rows)
    assert ok, f"Grounding check failed: {errors}"
    assert top_lively["zone"] in brief
    assert top_chill["zone"] in brief


def test_grounding_validator_catches_hallucinated_scores(fixture_db):
    rows = fetch_tonight_context(fixture_db)
    bad_response = "Go to 30th Ave / Broadway (lively=99.9) tonight!"
    ok, errors = validate_grounding(bad_response, rows)
    assert not ok
    assert any("ungrounded score" in e.lower() for e in errors)


def test_grounding_validator_rejects_unknown_zones(fixture_db):
    rows = fetch_tonight_context(fixture_db)
    ok, errors = validate_grounding("Try Williamsburg tonight!", rows)
    assert not ok
    assert any("verified zone" in e for e in errors)


def test_fresh_feed_has_no_caveat(fixture_db):
    brief = recommend_tonight(fixture_db, mode="both")
    assert "Caveat" not in brief


def test_stale_feed_requires_caveat(make_db):
    db = make_db(feed_age_hours=30.0)
    rows = fetch_tonight_context(db)
    brief = recommend_tonight(db, mode="both")
    assert "Caveat" in brief
    assert validate_grounding(brief, rows)[0]

    without_caveat = "\n".join(line for line in brief.splitlines() if "Caveat" not in line)
    ok, errors = validate_grounding(without_caveat, rows)
    assert not ok
    assert any("caveat" in e.lower() for e in errors)


def test_ask_dispatcher_without_key_returns_grounded_brief(fixture_db):
    rows = fetch_tonight_context(fixture_db)
    output = ask_dispatcher("Where's fun tonight?", db_path=fixture_db)
    assert output == recommend_tonight(fixture_db, mode="both")
    ok, errors = validate_grounding(output, rows)
    assert ok, f"ask_dispatcher failed grounding check: {errors}"

    prompt = build_llm_prompt("Where should I go tonight?", rows)
    for row in rows:
        assert row["zone"] in prompt
