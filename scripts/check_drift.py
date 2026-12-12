import duckdb


def main(db_path: str = "nyc_pulse.duckdb") -> None:
    con = duckdb.connect(db_path, read_only=True)
    try:
        captures = con.execute(
            "SELECT COUNT(DISTINCT captured_at) FROM gold.vibe_history"
        ).fetchone()[0]

        if captures < 2:
            print("Vibe drift check: fewer than 2 snapshots in gold.vibe_history yet.")
            return

        df = con.execute("""
            WITH ranked AS (
                SELECT
                    *,
                    DENSE_RANK() OVER (ORDER BY captured_at DESC) AS rn_desc
                FROM gold.vibe_history
            )
            SELECT
                curr.zone,
                prev.lively_score AS prev_lively,
                curr.lively_score AS curr_lively,
                ROUND(curr.lively_score - prev.lively_score, 2) AS lively_delta,
                prev.chill_score AS prev_chill,
                curr.chill_score AS curr_chill,
                ROUND(curr.chill_score - prev.chill_score, 2) AS chill_delta,
                ROUND(curr.feed_age_hours - prev.feed_age_hours, 2) AS age_delta_h
            FROM ranked curr
            JOIN ranked prev ON curr.zone = prev.zone
            WHERE curr.rn_desc = 1 AND prev.rn_desc = 2
            ORDER BY curr.lively_score DESC
        """).df()
    finally:
        con.close()

    print("VIBE DRIFT (LATEST VS PREVIOUS SNAPSHOT):")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
