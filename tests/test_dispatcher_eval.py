from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from dispatcher import (
    ask_dispatcher,
    build_llm_prompt,
    fetch_tonight_context,
    recommend_tonight,
    validate_grounding,
)

DB_PATH = str(ROOT / "nyc_pulse.duckdb")


def test_dispatcher_grounds_recommendations_in_gold_table():
    rows = fetch_tonight_context(DB_PATH)
    assert len(rows) > 0

    top_lively = max(rows, key=lambda r: r["lively_score"])
    top_chill = max(rows, key=lambda r: r["chill_score"])

    brief = recommend_tonight(DB_PATH, mode="both")
    ok, errors = validate_grounding(brief, rows)
    assert ok, f"Grounding check failed: {errors}"
    assert top_lively["zone"] in brief
    assert top_chill["zone"] in brief


def test_grounding_validator_catches_hallucinated_scores_and_missing_caveat():
    rows = fetch_tonight_context(DB_PATH)
    bad_response = "Go to 30th Ave / Broadway (lively=99.9) tonight!"
    ok, errors = validate_grounding(bad_response, rows)
    assert not ok
    assert any("ungrounded score" in e.lower() for e in errors)


def test_ask_dispatcher_returns_grounded_output():
    rows = fetch_tonight_context(DB_PATH)
    output = ask_dispatcher("Where's fun tonight?", db_path=DB_PATH)
    ok, errors = validate_grounding(output, rows)
    assert ok, f"ask_dispatcher failed grounding check: {errors}"

    prompt = build_llm_prompt("Where should I go tonight?", rows)
    for row in rows:
        assert row["zone"] in prompt
