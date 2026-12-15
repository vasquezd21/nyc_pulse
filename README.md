# NYC Pulse — Astoria / LIC Urban Intelligence

A grounded medallion data pipeline and Dispatcher for Astoria and Long Island City, NYC, built on DuckDB and `pytest`.

## Architecture
- **Bronze (`bronze.311_raw`, `bronze.crashes_raw`, `bronze.weather_raw`):** Raw payloads from NYC Open Data 311 (`erm2-nwe9`), NYPD Motor Vehicle Collisions (`h9gi-nx95`), and Open-Meteo with `_ingested_at` metadata.
- **Silver (`silver.nyc_311_zoned`, `silver.crashes_zoned`, `silver.weather_hourly`):** Typed, zoned records with deduplicated crash upserts keyed on `collision_id` and cached fallback when Socrata times out.
- **Gold (`gold.tonight_vibe`, `gold.vibe_history`):** Dual `lively_score` and `chill_score` mart with Bayesian noise smoothing, `feed_age_hours` freshness tracking, and timestamped drift snapshots.
- **Transformations (dbt):** Python ingests land bronze only, and a dbt project (`dbt_project/`, dbt-core + dbt-duckdb) builds all of silver and gold. Crash history is an incremental model (`delete+insert` on `collision_id`, full refresh disabled). Zoning is a shared macro. There are 45 dbt checks: data tests, singular tests, and unit tests that cover cleaning, zoning, incremental logic and the exact scoring formulas. `dbt source freshness` runs on the 311 feed.

## Key Engineering Decisions (`DECISIONS.md`)
- **Asymmetric time horizons:** 311 captures short-term neighborhood pulse (~36–40h lag on weekends), while NYPD collisions serve as a cumulative structural safety baseline.
- **Bayesian noise smoothing:** Small-sample noise shares regress toward a 20% prior so low-volume zones are not over-penalized.
- **Stale-feed transparency & grounding:** `feed_age_hours` over 24h triggers an explicit caveat in Dispatcher output and is verified by `validate_grounding()`.

## Commands
- `python scripts/run_pipeline.py` — Run full pipeline, snapshot logger, and `pytest` suite
- `dbt build --project-dir dbt_project --profiles-dir dbt_project` — Build dbt models and run their tests (from repo root)
- `python scripts/dispatcher.py "Where's fun tonight?"` — Deterministic brief (no API key required)
- `OPENAI_API_KEY="your_key_here" python scripts/dispatcher.py "Where should I go tonight?"` — Live LLM brief with grounding guardrail
