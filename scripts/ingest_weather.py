from datetime import datetime, timezone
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
        "wind_speed_unit": "mph",
        "timezone": "America/New_York",
        "past_days": 7,
        "forecast_days": 2,
    }
    resp = requests.get(WEATHER_URL, params=params, timeout=30)
    resp.raise_for_status()
    payload = resp.json()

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

    con.execute("CREATE SCHEMA IF NOT EXISTS silver")
    con.execute("""
        CREATE OR REPLACE TABLE silver.weather_hourly AS
        SELECT
            CAST(time AS TIMESTAMP) AS hour_ts,
            CAST(temperature_2m AS DOUBLE) AS temp_f,
            CAST(precipitation AS DOUBLE) AS precipitation_mm,
            CAST(wind_speed_10m AS DOUBLE) AS wind_kmh,
            (COALESCE(CAST(precipitation AS DOUBLE), 0.0) > 0.0) AS is_wet,
            _ingested_at
        FROM bronze.weather_raw
        QUALIFY ROW_NUMBER() OVER (PARTITION BY time ORDER BY _ingested_at DESC) = 1
    """)

    print("SILVER WEATHER SAMPLE (RECENT 4 HOURS):")
    print(
        con.execute("""
            SELECT hour_ts, temp_f, precipitation_mm, is_wet
            FROM silver.weather_hourly
            WHERE hour_ts <= CURRENT_TIMESTAMP
            ORDER BY hour_ts DESC
            LIMIT 4
        """).df().to_string(index=False)
    )
    con.close()


if __name__ == "__main__":
    main()
