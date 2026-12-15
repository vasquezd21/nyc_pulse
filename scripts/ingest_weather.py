from datetime import datetime, timezone
from pathlib import Path
import duckdb
import pandas as pd
import requests

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
ASTORIA_LAT = 40.768
ASTORIA_LON = -73.920


def main() -> None:
    params = {
        "latitude": ASTORIA_LAT,
        "longitude": ASTORIA_LON,
        "hourly": "temperature_2m,precipitation,wind_speed_10m",
        "temperature_unit": "fahrenheit",
        "wind_speed_unit": "kmh",
        "timezone": "America/New_York",
        "past_days": 7,
        "forecast_days": 2,
    }
    try:
        resp = requests.get(WEATHER_URL, params=params, timeout=30)
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException as exc:
        if not Path("nyc_pulse.duckdb").exists():
            raise
        con_check = duckdb.connect("nyc_pulse.duckdb", read_only=True)
        try:
            has_bronze = con_check.execute(
                "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'bronze' AND table_name = 'weather_raw'"
            ).fetchone()[0] > 0
            cached = (
                con_check.execute("SELECT COUNT(*), MAX(time) FROM bronze.weather_raw").fetchone()
                if has_bronze
                else (0, None)
            )
        finally:
            con_check.close()
        if cached[0] > 0:
            print(
                f"Warning: weather request failed ({exc}); keeping {cached[0]} existing "
                f"bronze.weather_raw rows (through {cached[1]})."
            )
            return
        raise

    hourly = payload["hourly"]
    ingested_at = datetime.now(timezone.utc).isoformat()
    raw_df = pd.DataFrame({
        "time": hourly["time"],
        "temperature_2m": hourly["temperature_2m"],
        "precipitation": hourly["precipitation"],
        "wind_speed_10m": hourly["wind_speed_10m"],
        "_ingested_at": ingested_at,
    })

    con = duckdb.connect("nyc_pulse.duckdb")
    con.execute("CREATE SCHEMA IF NOT EXISTS bronze")
    con.execute("CREATE OR REPLACE TABLE bronze.weather_raw AS SELECT * FROM raw_df")

    n, first_hour, last_hour = con.execute(
        "SELECT COUNT(*), MIN(time), MAX(time) FROM bronze.weather_raw"
    ).fetchone()
    print(f"BRONZE WEATHER: {n} hourly rows ({first_hour} to {last_hour}); dbt builds silver.weather_hourly.")
    con.close()


if __name__ == "__main__":
    main()
