from datetime import datetime, timezone
from pathlib import Path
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
    try:
        session = build_session()
        resp = session.get(CRASHES_URL, params=params, timeout=45)
        resp.raise_for_status()
        rows = resp.json()
    except requests.RequestException as exc:
        if not Path("nyc_pulse.duckdb").exists():
            raise
        con_check = duckdb.connect("nyc_pulse.duckdb", read_only=True)
        try:
            has_bronze = con_check.execute(
                "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'bronze' AND table_name = 'crashes_raw'"
            ).fetchone()[0] > 0
        finally:
            con_check.close()
        if has_bronze:
            # dbt's incremental model skips an already-merged pull, so history is untouched.
            print(f"WARNING: Crashes API failed ({exc}); keeping cached bronze.crashes_raw pull.")
            return
        raise

    ingested_at = datetime.now(timezone.utc).isoformat()
    con = duckdb.connect("nyc_pulse.duckdb")
    # Bronze only: the latest pull, replaced each run. dbt upserts it into the cumulative
    # silver.crashes_zoned (stg_crashes_zoned), which is where crash history lives.
    con.execute("CREATE SCHEMA IF NOT EXISTS bronze")
    raw_df = pd.DataFrame(rows)
    raw_df["_ingested_at"] = ingested_at
    con.execute("CREATE OR REPLACE TABLE bronze.crashes_raw AS SELECT * FROM raw_df")
    n, newest = con.execute("SELECT COUNT(*), MAX(crash_date) FROM bronze.crashes_raw").fetchone()
    print(f"BRONZE CRASHES: {n} collisions (newest {newest}); dbt upserts into silver.crashes_zoned.")
    con.close()


if __name__ == "__main__":
    main()
