import duckdb


def main(db_path: str = "nyc_pulse.duckdb") -> None:
    con = duckdb.connect(db_path)
    con.execute("CREATE SCHEMA IF NOT EXISTS gold")

    # Per-zone structural crash baseline, rebuilt from the cumulative silver.crashes_zoned
    # each run. Weather match only covers the ~7 days Open-Meteo history we ingest.
    con.execute("""
        CREATE OR REPLACE TABLE gold.zone_weather_crashes AS
        SELECT
            c.zone,
            COUNT(*) AS total_crashes,
            SUM(c.persons_injured) AS total_injured,
            COUNT(w.hour_ts) AS weather_matched_crashes,
            COUNT(*) FILTER (WHERE w.is_wet) AS wet_weather_crashes,
            ROUND(AVG(w.temp_f), 1) AS avg_temp_f_at_crash
        FROM silver.crashes_zoned c
        LEFT JOIN silver.weather_hourly w USING (hour_ts)
        WHERE c.zone NOT IN ('Missing Coords', 'Outside Box')
        GROUP BY c.zone
    """)

    con.execute("""
        CREATE OR REPLACE TABLE gold.tonight_vibe AS
        WITH latest_wx AS (
            SELECT temp_f, precipitation_mm, wind_kmh, is_wet
            FROM silver.weather_hourly
            WHERE hour_ts <= CURRENT_TIMESTAMP
            ORDER BY hour_ts DESC
            LIMIT 1
        ),
        base AS (
            SELECT
                p.zone,
                p.total_reports AS reports_311,
                p.noise_reports,
                ROUND((p.noise_reports + 5.0) / (p.total_reports + 25.0), 2) AS smoothed_noise_share,
                COALESCE(c.total_crashes, 0) AS crashes,
                COALESCE(c.total_injured, 0) AS injured,
                ROUND(COALESCE(c.total_injured, 0) * 1.0 / NULLIF(c.total_crashes, 0), 2) AS injury_per_crash,
                ROUND(w.temp_f, 1) AS now_temp_f,
                w.is_wet AS now_wet,
                ROUND(EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - p.latest_report_at)) / 3600.0, 1) AS feed_age_hours
            FROM gold.zone_pulse p
            LEFT JOIN gold.zone_weather_crashes c USING (zone)
            CROSS JOIN latest_wx w
        )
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
            feed_age_hours,
            ROUND(
                55.0
                + LEAST(reports_311 * 0.08, 20.0)
                + CASE
                    WHEN smoothed_noise_share BETWEEN 0.14 AND 0.26 THEN 6.0
                    WHEN smoothed_noise_share > 0.26 THEN -4.0
                    ELSE 0.0
                  END
                - (COALESCE(injury_per_crash, 0.0) * 12.0)
                - CASE WHEN now_wet THEN 12.0 ELSE 0.0 END,
                1
            ) AS lively_score,
            ROUND(
                68.0
                - (smoothed_noise_share * 40.0)
                - (COALESCE(injury_per_crash, 0.0) * 15.0)
                + CASE WHEN reports_311 < 80 THEN 6.0 ELSE 0.0 END
                - CASE WHEN now_wet THEN 10.0 ELSE 0.0 END,
                1
            ) AS chill_score
        FROM base
        ORDER BY lively_score DESC
    """)

    print(con.execute("""
        SELECT zone, reports_311, smoothed_noise_share, injury_per_crash, lively_score, chill_score, feed_age_hours
        FROM gold.tonight_vibe
    """).df().to_string(index=False))
    con.close()


if __name__ == "__main__":
    main()
