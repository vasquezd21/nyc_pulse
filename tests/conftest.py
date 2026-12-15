"""Synthetic DuckDB fixtures so code tests don't depend on the live nyc_pulse.duckdb.

The factory writes the inputs build_gold.py reads (gold.zone_pulse, silver.crashes_zoned,
silver.weather_hourly) with known values, then runs the real build_gold.main() on them.
Timestamps are naive local time, matching how the ingest scripts store them.
"""
from datetime import datetime, timedelta
from pathlib import Path
import sys

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_gold  # noqa: E402

# zone -> (total_reports, noise_reports)
ZONE_PULSE = {
    "30th Ave / Broadway": (300, 60),
    "Steinway / East Astoria": (120, 24),
    "Queensboro / LIC": (50, 0),
    "Ditmars / Waterfront": (10, 8),  # tiny sample, raw noise share 0.8
}

# zone -> list of persons_injured per crash. Ditmars has no crashes.
CRASHES = {
    "30th Ave / Broadway": [1, 1, 0, 0],  # 0.5 injuries/crash
    "Steinway / East Astoria": [0],  # 0.0
    "Queensboro / LIC": [2, 0],  # 1.0
    "Outside Box": [5],  # must not reach gold
    "Missing Coords": [5],  # must not reach gold
}

PAST_TEMP_F = 51.0
FUTURE_TEMP_F = 70.0


@pytest.fixture
def make_db(tmp_path):
    """Return a builder: make_db(wet=False, feed_age_hours=2.0) -> path to a built DB."""
    counter = iter(range(1000))

    def _make(wet: bool = False, feed_age_hours: float = 2.0) -> str:
        path = str(tmp_path / f"fixture_{next(counter)}.duckdb")
        now = datetime.now().replace(microsecond=0)
        past_hour = now.replace(minute=0, second=0) - timedelta(hours=1)
        future_hour = past_hour + timedelta(hours=3)

        con = duckdb.connect(path)
        try:
            con.execute("CREATE SCHEMA gold")
            con.execute("CREATE SCHEMA silver")
            con.execute("""
                CREATE TABLE gold.zone_pulse (
                    zone VARCHAR, total_reports BIGINT, noise_reports BIGINT,
                    latest_report_at TIMESTAMP, missing_coords BIGINT
                )
            """)
            latest = now - timedelta(hours=feed_age_hours)
            for zone, (total, noise) in ZONE_PULSE.items():
                con.execute(
                    "INSERT INTO gold.zone_pulse VALUES (?, ?, ?, ?, 0)",
                    [zone, total, noise, latest],
                )

            con.execute("""
                CREATE TABLE silver.crashes_zoned (
                    collision_id VARCHAR, crash_at TIMESTAMP, hour_ts TIMESTAMP,
                    borough VARCHAR, zip_code VARCHAR, lat DOUBLE, lon DOUBLE, zone VARCHAR,
                    persons_injured INTEGER, persons_killed INTEGER,
                    factor_1 VARCHAR, vehicle_1 VARCHAR, _ingested_at VARCHAR
                )
            """)
            cid = 0
            for zone, injuries in CRASHES.items():
                for injured in injuries:
                    cid += 1
                    # First 30th Ave crash lands in the past weather hour; the rest predate weather.
                    hour = past_hour if cid == 1 else past_hour - timedelta(days=30)
                    con.execute(
                        "INSERT INTO silver.crashes_zoned VALUES (?, ?, ?, 'QUEENS', '11103', 40.77, -73.92, ?, ?, 0, NULL, NULL, 'fixture')",
                        [str(cid), hour, hour, zone, injured],
                    )

            con.execute("""
                CREATE TABLE silver.weather_hourly (
                    hour_ts TIMESTAMP, temp_f DOUBLE, precipitation_mm DOUBLE,
                    wind_kmh DOUBLE, is_wet BOOLEAN, _ingested_at VARCHAR
                )
            """)
            # Latest past hour carries the requested wetness; a future forecast hour has the
            # opposite wetness and a different temp, and must be ignored by build_gold.
            con.execute(
                "INSERT INTO silver.weather_hourly VALUES (?, ?, ?, 10.0, ?, 'fixture')",
                [past_hour, PAST_TEMP_F, 2.0 if wet else 0.0, wet],
            )
            con.execute(
                "INSERT INTO silver.weather_hourly VALUES (?, ?, ?, 10.0, ?, 'fixture')",
                [future_hour, FUTURE_TEMP_F, 0.0 if wet else 2.0, not wet],
            )
        finally:
            con.close()

        build_gold.main(path)
        return path

    return _make


@pytest.fixture
def fixture_db(make_db):
    """A fresh, dry fixture DB with gold.tonight_vibe built."""
    return make_db()


def gold_rows(db_path: str) -> dict[str, dict]:
    con = duckdb.connect(db_path, read_only=True)
    try:
        df = con.execute("SELECT * FROM gold.tonight_vibe").df()
    finally:
        con.close()
    return {r["zone"]: r for r in df.to_dict(orient="records")}
