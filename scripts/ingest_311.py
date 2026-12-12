from datetime import datetime, timezone
import duckdb
import pandas as pd
import requests

NYC_311_URL = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"
ASTORIA_BOX = (40.750, 40.785, -73.940, -73.900)  # rough lat/lon bounds around Astoria/LIC


def assign_zone(lat: float, lon: float) -> str:
    if pd.isna(lat) or pd.isna(lon):
        return "Unknown"
    if lat >= 40.772 and lon <= -73.918:
        return "Ditmars / Waterfront"
    if lat >= 40.760 and lon <= -73.912:
        return "30th Ave / Broadway"
    if lat < 40.760 and lon <= -73.925:
        return "Queensboro / LIC"
    return "Steinway / East Astoria"


def main() -> None:
    params = {
        "$limit": 500,
        "$order": "created_date DESC",
        "$where": (
            f"latitude between {ASTORIA_BOX[0]} and {ASTORIA_BOX[1]} "
            f"and longitude between {ASTORIA_BOX[2]} and {ASTORIA_BOX[3]}"
        ),
    }
    try:
        resp = requests.get(NYC_311_URL, params=params, timeout=20)
        resp.raise_for_status()
        rows = resp.json()
    except requests.RequestException as exc:
        con_check = duckdb.connect("nyc_pulse.duckdb", read_only=True)
        try:
            has_silver = con_check.execute(
                "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'silver' AND table_name = 'nyc_311_zoned'"
            ).fetchone()[0] > 0
            cached_count = (
                con_check.execute("SELECT COUNT(*) FROM silver.nyc_311_zoned").fetchone()[0]
                if has_silver
                else 0
            )
        finally:
            con_check.close()
        if cached_count > 0:
            print(f"Warning: 311 request failed ({exc}); keeping {cached_count} existing silver.nyc_311_zoned rows.")
            return
        raise

    ingested_at = datetime.now(timezone.utc).isoformat()
    con = duckdb.connect("nyc_pulse.duckdb")

    # 1. BRONZE: keep raw-ish records + ingestion timestamp
    con.execute("CREATE SCHEMA IF NOT EXISTS bronze")
    raw_df = pd.DataFrame(rows)
    raw_df["_ingested_at"] = ingested_at
    con.execute("CREATE OR REPLACE TABLE bronze.nyc_311_raw AS SELECT * FROM raw_df")

    # 2. SILVER: deduplicate, cast types, assign neighborhood zone
    con.execute("CREATE SCHEMA IF NOT EXISTS silver")
    con.execute("""
        CREATE OR REPLACE TABLE silver.nyc_311_clean AS
        SELECT DISTINCT
            CAST(unique_key AS VARCHAR) AS complaint_id,
            TRY_CAST(created_date AS TIMESTAMP) AS created_at,
            COALESCE(NULLIF(TRIM(complaint_type), ''), 'Unspecified') AS complaint_type,
            NULLIF(TRIM(descriptor), '') AS descriptor,
            NULLIF(TRIM(incident_zip), '') AS zip_code,
            TRY_CAST(latitude AS DOUBLE) AS lat,
            TRY_CAST(longitude AS DOUBLE) AS lon,
            _ingested_at
        FROM bronze.nyc_311_raw
        WHERE unique_key IS NOT NULL
    """)

    silver_df = con.execute("SELECT * FROM silver.nyc_311_clean").df()
    silver_df["zone"] = [
        assign_zone(lat, lon) for lat, lon in zip(silver_df["lat"], silver_df["lon"])
    ]
    con.register("silver_tagged", silver_df)
    con.execute("""
        CREATE OR REPLACE TABLE silver.nyc_311_zoned AS
        SELECT
            complaint_id,
            created_at,
            complaint_type,
            descriptor,
            zip_code,
            lat,
            lon,
            zone,
            _ingested_at
        FROM silver_tagged
    """)

    # 3. GOLD: neighborhood summary + basic quality check counts
    con.execute("CREATE SCHEMA IF NOT EXISTS gold")
    con.execute("""
        CREATE OR REPLACE TABLE gold.zone_pulse AS
        SELECT
            zone,
            COUNT(*) AS total_reports,
            COUNT(*) FILTER (WHERE LOWER(complaint_type) LIKE '%noise%') AS noise_reports,
            MAX(created_at) AS latest_report_at,
            COUNT(*) FILTER (WHERE lat IS NULL OR lon IS NULL) AS missing_coords
        FROM silver.nyc_311_zoned
        GROUP BY zone
        ORDER BY total_reports DESC
    """)

    print("GOLD ZONE PULSE:")
    print(con.execute("SELECT * FROM gold.zone_pulse").df().to_string(index=False))
    con.close()


if __name__ == "__main__":
    main()