from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from dispatcher import build_llm_prompt, fetch_tonight_context, recommend_tonight

DB_PATH = str(ROOT / "nyc_pulse.duckdb")


def test_dispatcher_grounds_recommendations_in_gold_table():
    rows = fetch_tonight_context(DB_PATH)
    assert len(rows) > 0

    top_lively = max(rows, key=lambda r: r["lively_score"])
    top_chill = max(rows, key=lambda r: r["chill_score"])

    brief = recommend_tonight(DB_PATH, mode="both")
    assert top_lively["zone"] in brief
    assert str(top_lively["lively_score"]) in brief
    assert top_chill["zone"] in brief
    assert str(top_chill["chill_score"]) in brief
    assert f"{rows[0]['now_temp_f']}°F" in brief


def test_dispatcher_flags_stale_feeds_and_builds_llm_prompt():
    rows = fetch_tonight_context(DB_PATH)
    max_age = max(float(r["feed_age_hours"]) for r in rows)
    brief = recommend_tonight(DB_PATH)

    if max_age > 24.0:
        assert "Caveat:" in brief

    prompt = build_llm_prompt("Where should I go tonight?", rows)
    for row in rows:
        assert row["zone"] in prompt
