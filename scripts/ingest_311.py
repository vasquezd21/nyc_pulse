from datetime import datetime, timezone
from pathlib import Path
import duckdb
import pandas as pd
import requests

NYC_311_URL = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"
ASTORIA_BOX = (40.750, 40.785, -73.940, -73.900)  # rough lat/lon bounds around Astoria/LIC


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
        if not Path("nyc_pulse.duckdb").exists():
            raise
        con_check = duckdb.connect("nyc_pulse.duckdb", read_only=True)
        try:
            has_bronze = con_check.execute(
                "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'bronze' AND table_name = 'nyc_311_raw'"
            ).fetchone()[0] > 0
            cached_count = (
                con_check.execute("SELECT COUNT(*) FROM bronze.nyc_311_raw").fetchone()[0]
                if has_bronze
                else 0
            )
        finally:
            con_check.close()
        if cached_count > 0:
            print(f"Warning: 311 request failed ({exc}); keeping {cached_count} existing bronze.nyc_311_raw rows.")
            return
        raise

    ingested_at = datetime.now(timezone.utc).isoformat()
    con = duckdb.connect("nyc_pulse.duckdb")

    # Bronze only: raw records + ingestion timestamp. dbt owns silver/gold.
    con.execute("CREATE SCHEMA IF NOT EXISTS bronze")
    raw_df = pd.DataFrame(rows)
    raw_df["_ingested_at"] = ingested_at
    con.execute("CREATE OR REPLACE TABLE bronze.nyc_311_raw AS SELECT * FROM raw_df")

    n, newest = con.execute(
        "SELECT COUNT(*), MAX(created_date) FROM bronze.nyc_311_raw"
    ).fetchone()
    print(f"BRONZE 311: {n} complaints (newest {newest}); dbt builds silver.nyc_311_* and gold.zone_pulse.")
    con.close()


if __name__ == "__main__":
    main()