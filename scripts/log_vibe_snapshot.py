import duckdb


def main(db_path: str = "nyc_pulse.duckdb", min_interval_minutes: int = 15) -> None:
    con = duckdb.connect(db_path)
    con.execute("CREATE SCHEMA IF NOT EXISTS gold")
    con.execute("""
        CREATE TABLE IF NOT EXISTS gold.vibe_history (
            captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            zone VARCHAR,
            reports_311 BIGINT,
            smoothed_noise_share DOUBLE,
            injury_per_crash DOUBLE,
            now_temp_f DOUBLE,
            now_wet BOOLEAN,
            feed_age_hours DOUBLE,
            lively_score DOUBLE,
            chill_score DOUBLE
        )
    """)

    recent = con.execute("""
        SELECT EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - MAX(captured_at))) / 60.0
        FROM gold.vibe_history
    """).fetchone()[0]

    if recent is not None and recent < min_interval_minutes:
        total = con.execute("SELECT COUNT(*) FROM gold.vibe_history").fetchone()[0]
        print(
            f"Skipped snapshot: last capture was {recent:.1f}m ago (< {min_interval_minutes}m cooldown; total rows: {total})."
        )
        con.close()
        return

    con.execute("""
        INSERT INTO gold.vibe_history (
            captured_at,
            zone,
            reports_311,
            smoothed_noise_share,
            injury_per_crash,
            now_temp_f,
            now_wet,
            feed_age_hours,
            lively_score,
            chill_score
        )
        SELECT
            CURRENT_TIMESTAMP,
            zone,
            reports_311,
            smoothed_noise_share,
            injury_per_crash,
            now_temp_f,
            now_wet,
            feed_age_hours,
            lively_score,
            chill_score
        FROM gold.tonight_vibe
    """)
    total = con.execute("SELECT COUNT(*) FROM gold.vibe_history").fetchone()[0]
    print(f"Logged snapshot to gold.vibe_history (total history rows: {total}).")
    con.close()


if __name__ == "__main__":
    main()
