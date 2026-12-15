"""Data-quality checks on the real nyc_pulse.duckdb (marker: data; run by run_pipeline.py)."""
from pathlib import Path
import warnings
import duckdb
import pytest

pytestmark = pytest.mark.data

DB_PATH = Path(__file__).resolve().parent.parent / "nyc_pulse.duckdb"


@pytest.fixture(scope="module")
def vibe_rows():
    assert DB_PATH.exists(), f"Missing database at {DB_PATH}"
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        rows = con.execute("""
            SELECT
                zone,
                reports_311,
                noise_reports,
                smoothed_noise_share,
                crashes,
                injured,
                injury_per_crash,
                now_temp_f,
                now_wet,
                lively_score,
                chill_score
            FROM gold.tonight_vibe
        """).fetchall()
    finally:
        con.close()
    assert len(rows) > 0, "gold.tonight_vibe is empty"
    return rows


def test_zones_are_non_null_and_unique(vibe_rows):
    zones = [r[0] for r in vibe_rows]
    assert all(z is not None and len(z.strip()) > 0 for z in zones)
    assert len(zones) == len(set(zones))


def test_counts_and_rates_are_valid(vibe_rows):
    for (
        zone,
        reports_311,
        noise_reports,
        smoothed_noise_share,
        crashes,
        injured,
        injury_per_crash,
        _temp_f,
        _wet,
        lively_score,
        chill_score,
    ) in vibe_rows:
        assert reports_311 >= 0, f"{zone}: negative 311 reports"
        assert 0 <= noise_reports <= reports_311, f"{zone}: noise_reports out of bounds"
        assert 0.0 <= smoothed_noise_share <= 1.0, f"{zone}: smoothed_noise_share out of bounds"
        assert crashes >= 0, f"{zone}: negative crashes"
        assert injured >= 0, f"{zone}: negative injuries"
        if crashes > 0:
            assert injury_per_crash >= 0.0, f"{zone}: negative injury_per_crash"
        assert 0.0 <= lively_score <= 120.0, f"{zone}: lively_score unexpected ({lively_score})"
        assert 0.0 <= chill_score <= 120.0, f"{zone}: chill_score unexpected ({chill_score})"


def test_no_nan_scores(vibe_rows):
    for row in vibe_rows:
        lively_score, chill_score = row[9], row[10]
        assert lively_score is not None and lively_score == lively_score
        assert chill_score is not None and chill_score == chill_score


STALE_WARN_HOURS = 48.0  # normal upstream 311 publishing lag can approach this on weekends
STALE_FAIL_HOURS = 96.0  # beyond this, ingestion itself is likely broken


def test_feed_age_is_valid_and_fresh(vibe_rows):
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        ages = con.execute("SELECT zone, feed_age_hours FROM gold.tonight_vibe").fetchall()
    finally:
        con.close()
    for zone, age in ages:
        assert age is not None and age == age, f"{zone}: missing feed_age_hours"
        assert age >= 0.0, f"{zone}: negative feed_age_hours ({age})"
        assert age <= STALE_FAIL_HOURS, (
            f"{zone}: feed is {age}h old (> {STALE_FAIL_HOURS}h) — check ingest_311.py and the Socrata feed"
        )
        if age > STALE_WARN_HOURS:
            warnings.warn(
                f"{zone}: 311 feed is {age}h old (> {STALE_WARN_HOURS}h); likely upstream publishing lag",
                stacklevel=1,
            )


def test_crashes_table_has_unique_collision_ids():
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        total, distinct = con.execute("""
            SELECT COUNT(*), COUNT(DISTINCT collision_id)
            FROM silver.crashes_zoned
        """).fetchone()
    finally:
        con.close()
    assert total > 0, "silver.crashes_zoned is empty"
    assert total == distinct, f"Duplicate collision_id rows detected ({total} vs {distinct})"
