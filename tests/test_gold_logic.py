"""Code tests for the dbt gold marts and log_vibe_snapshot.py against the synthetic fixture DB."""
import math

import duckdb
import pytest

import log_vibe_snapshot
from conftest import CRASHES, PAST_TEMP_F, ZONE_PULSE, gold_rows


def test_one_row_per_pulse_zone(fixture_db):
    rows = gold_rows(fixture_db)
    assert set(rows) == set(ZONE_PULSE)


def test_noise_share_is_bayesian_smoothed(fixture_db):
    rows = gold_rows(fixture_db)
    for zone, (total, noise) in ZONE_PULSE.items():
        expected = round((noise + 5.0) / (total + 25.0), 2)
        assert rows[zone]["smoothed_noise_share"] == pytest.approx(expected), zone
    # Small sample is pulled well below its raw 0.8 share toward the 20% prior.
    assert rows["Ditmars / Waterfront"]["smoothed_noise_share"] < 0.4


def test_crash_baseline_comes_from_silver_crashes(fixture_db):
    rows = gold_rows(fixture_db)
    for zone in ZONE_PULSE:
        injuries = CRASHES.get(zone, [])
        assert rows[zone]["crashes"] == len(injuries), zone
        assert rows[zone]["injured"] == sum(injuries), zone
    assert rows["30th Ave / Broadway"]["injury_per_crash"] == pytest.approx(0.5)
    assert rows["Queensboro / LIC"]["injury_per_crash"] == pytest.approx(1.0)
    # No crashes -> NULL rate, not 0 or NaN-from-division.
    ditmars_rate = rows["Ditmars / Waterfront"]["injury_per_crash"]
    assert ditmars_rate is None or (isinstance(ditmars_rate, float) and math.isnan(ditmars_rate))


def test_zone_weather_crashes_excludes_unzoned_and_matches_weather(fixture_db):
    con = duckdb.connect(fixture_db, read_only=True)
    try:
        df = con.execute("SELECT * FROM gold.zone_weather_crashes").df()
    finally:
        con.close()
    by_zone = {r["zone"]: r for r in df.to_dict(orient="records")}
    assert "Outside Box" not in by_zone
    assert "Missing Coords" not in by_zone
    assert by_zone["30th Ave / Broadway"]["weather_matched_crashes"] == 1
    assert by_zone["Queensboro / LIC"]["weather_matched_crashes"] == 0


def test_uses_latest_past_weather_not_forecast(fixture_db):
    for row in gold_rows(fixture_db).values():
        assert row["now_temp_f"] == pytest.approx(PAST_TEMP_F)
        assert not row["now_wet"]


def test_wet_weather_penalizes_both_scores(make_db):
    dry = gold_rows(make_db(wet=False))
    wet = gold_rows(make_db(wet=True))
    for zone in ZONE_PULSE:
        assert dry[zone]["lively_score"] - wet[zone]["lively_score"] == pytest.approx(12.0), zone
        assert dry[zone]["chill_score"] - wet[zone]["chill_score"] == pytest.approx(10.0), zone


def test_feed_age_hours_tracks_latest_report(make_db):
    rows = gold_rows(make_db(feed_age_hours=30.0))
    for zone, row in rows.items():
        assert row["feed_age_hours"] == pytest.approx(30.0, abs=0.2), zone


def test_snapshot_respects_cooldown(fixture_db):
    log_vibe_snapshot.main(fixture_db)
    log_vibe_snapshot.main(fixture_db)  # within 15 min -> skipped
    con = duckdb.connect(fixture_db, read_only=True)
    try:
        n = con.execute("SELECT COUNT(*) FROM gold.vibe_history").fetchone()[0]
    finally:
        con.close()
    assert n == len(ZONE_PULSE)
