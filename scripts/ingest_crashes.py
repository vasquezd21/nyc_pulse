from datetime import datetime, timezone
import duckdb
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

CRASHES_URL = "https://data.cityofnewyork.us/resource/h9gi-nx95.json"
ASTORIA_BOX = (40.750, 40.785, -73.940, -73.900)


def build_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=1.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    return session


def assign_zone(lat: float, lon: float) -> str:
    if pd.isna(lat) or pd.isna(lon):
        return "Missing Coords"
    if lat >= 40.772 and lon <= -73.918:
        return "Ditmars / Waterfront"
    if lat >= 40.760 and lon <= -73.912:
        return "30th Ave / Broadway"
    if lat < 40.760 and lon <= -73.925:
        return "Queensboro / LIC"
    if ASTORIA_BOX[0] <= lat <= ASTORIA_BOX[1] and ASTORIA_BOX[2] <= lon <= ASTORIA_BOX[3]:
        return "Steinway / East Astoria"
    return "Outside Box"


def main() -> None:
    params = {
        "$limit": 250,
        "$order": "crash_date DESC, crash_time DESC",
        "$where": (
            "crash_date >= '2026-06-01T00:00:00' "
            f"and latitude between {ASTORIA_BOX[0]} and {ASTORIA_BOX[1]} "
            f"and longitude between {ASTORIA_BOX[2]} and {ASTORIA_BOX[3]}"
        ),
    }
    con = duckdb.connect("nyc_pulse.duckdb")
    try:
        session = build_session()
        resp = session.get(CRASHES_URL, params=params, timeout=45)
        resp.raise_for_status()
        rows = resp.json()
    except requests.RequestException as exc:
        existing = con.execute("""
            SELECT COUNT(*) FROM information_schema.tables
            WHERE table_schema = 'silver' AND table_name = 'crashes_zoned'
        """).fetchone()[0]
        if existing:
            print(f"WARNING: Crashes API timed out ({exc}); keeping cached silver.crashes_zoned baseline.")
            con.close()
            return
        con.close()
        raise

    ingested_at = datetime.now(timezone.utc).isoformat()
    con.execute("CREATE SCHEMA IF NOT EXISTS bronze")
    raw_df = pd.DataFrame(rows)
    raw_df["_ingested_at"] = ingested_at
    con.execute("CREATE OR REPLACE TABLE bronze.crashes_raw AS SELECT * FROM raw_df")

    con.execute("CREATE SCHEMA IF NOT EXISTS silver")
    con.execute("""
        CREATE OR REPLACE TABLE silver.crashes_clean AS
        WITH parsed AS (
            SELECT
                CAST(collision_id AS VARCHAR) AS collision_id,
                TRY_CAST(
                    STRPTIME(
                        SUBSTR(CAST(crash_date AS VARCHAR), 1, 10) || ' ' || TRIM(COALESCE(CAST(crash_time AS VARCHAR), '00:00')),
                        ['%Y-%m-%d %H:%M', '%Y-%m-%d %H:%M:%S']
                    ) AS TIMESTAMP
                ) AS crash_at,
                NULLIF(TRIM(borough), '') AS borough,
                NULLIF(TRIM(zip_code), '') AS zip_code,
                TRY_CAST(latitude AS DOUBLE) AS lat,
                TRY_CAST(longitude AS DOUBLE) AS lon,
                COALESCE(TRY_CAST(number_of_persons_injured AS INTEGER), 0) AS persons_injured,
                COALESCE(TRY_CAST(number_of_persons_killed AS INTEGER), 0) AS persons_killed,
                NULLIF(TRIM(contributing_factor_vehicle_1), '') AS factor_1,
                NULLIF(TRIM(vehicle_type_code1), '') AS vehicle_1,
                _ingested_at
            FROM bronze.crashes_raw
            WHERE collision_id IS NOT NULL
        )
        SELECT
            collision_id,
            crash_at,
            DATE_TRUNC('hour', crash_at) AS hour_ts,
            borough,
            zip_code,
            lat,
            lon,
            persons_injured,
            persons_killed,
            factor_1,
            vehicle_1,
            _ingested_at
        FROM parsed
        QUALIFY ROW_NUMBER() OVER (PARTITION BY collision_id ORDER BY crash_at DESC NULLS LAST) = 1
    """)

    silver_df = con.execute("SELECT * FROM silver.crashes_clean").df()
    silver_df["zone"] = [
        assign_zone(lat, lon) for lat, lon in zip(silver_df["lat"], silver_df["lon"])
    ]
    con.register("crashes_tagged", silver_df)

    con.execute("""
        CREATE TABLE IF NOT EXISTS silver.crashes_zoned AS
        SELECT * FROM crashes_tagged WHERE 1 = 0
    """)
    con.execute("""
        DELETE FROM silver.crashes_zoned
        WHERE collision_id IN (SELECT collision_id FROM crashes_tagged)
    """)
    con.execute("""
        INSERT INTO silver.crashes_zoned
        SELECT
            collision_id,
            crash_at,
            hour_ts,
            borough,
            zip_code,
            lat,
            lon,
            zone,
            persons_injured,
            persons_killed,
            factor_1,
            vehicle_1,
            _ingested_at
        FROM crashes_tagged
    """)

    print("SILVER CRASHES BY ZONE (DEDUPED CUMULATIVE):")
    print(
        con.execute("""
            SELECT
                zone,
                COUNT(*) AS crashes,
                SUM(persons_injured) AS injured,
                MAX(crash_at) AS latest_crash_at
            FROM silver.crashes_zoned
            GROUP BY zone
            ORDER BY crashes DESC
        """).df().to_string(index=False)
    )
    con.close()


if __name__ == "__main__":
    main()
