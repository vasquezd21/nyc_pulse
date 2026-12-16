# Engineering & Modeling Decisions

## 2026-12-12 — Asymmetric Time Windows (Live 311 vs. Structural Crash Baseline)
- **Context:** A 500-row pull of NYC 311 spans ~36 hours, whereas 250–500 rows of NYPD collisions spans 3+ months with a multi-day reporting lag.
- **Decision:** Treat 311 as the short-term activity signal (`reports_311`, `smoothed_noise_share`) and NYPD crashes as a cumulative structural risk baseline (`injury_per_crash`), deduplicated via upsert on `collision_id`.

## 2026-12-12 — Bayesian Smoothing on Noise Share
- **Context:** Low-volume zones like `Ditmars / Waterfront` (35 reports) swung to 40% noise on a handful of calls, unfairly penalizing their `chill_score`.
- **Decision:** Smooth noise share with `(noise_reports + 5.0) / (total_reports + 25.0)` so small samples regress toward a 20% prior until enough volume accumulates.

## 2026-12-12 — Upstream 311 Publishing Lag & Grounded Dispatcher
- **Context:** NYC Open Data 311 feeds lag ~36–40 hours on weekends.
- **Decision:** Allow `feed_age_hours <= 48.0` in data quality tests, emit an explicit stale-data caveat whenever `feed_age_hours > 24.0`, and validate all Dispatcher outputs against `gold.tonight_vibe` rows.

## 2026-12-14 — Two-Tier Freshness Check
- **Context:** The hard `feed_age_hours <= 48.0` test failed the pipeline whenever NYC's weekend 311 publishing lag ran long, even though ingestion was working.
- **Decision:** Warn (pytest warning) between 48h and 96h; fail only above 96h, where stale data most likely means ingestion itself is broken. The Dispatcher's 24h stale caveat is unchanged.

## 2026-12-14 — 311 Freshness via dbt Source Freshness
- **Context:** Moving the 311 silver/gold layers into dbt made source freshness available natively.
- **Decision:** `bronze.nyc_311_raw` uses `loaded_at_field` = newest `created_date` (converted from New York local time), with the same 48h warn / 96h error thresholds as the pytest freshness check. It measures upstream publishing lag, not our ingest time, since we re-pull hourly regardless.

## 2026-12-14 — Crash History as a Protected dbt Incremental Model
- **Context:** The NYPD pull is capped at the latest 250 collisions, so `silver.crashes_zoned` is the only copy of older crashes. A routine `dbt build --full-refresh` would rebuild it from a single pull and silently drop that history.
- **Decision:** `stg_crashes_zoned` is incremental (`unique_key=collision_id`, `delete+insert`, so NYPD revisions overwrite), `on_schema_change='fail'`, and `full_refresh=false`. An `_ingested_at` filter skips a bronze pull that has already been merged, for example when the API failed and bronze is stale.

## 2026-12-14 — Gold Marts in dbt; Snapshot History Stays in Python
- **Context:** With every silver table in dbt, `build_gold.py` was the last Python transform.
- **Decision:** `zone_weather_crashes` and `tonight_vibe` are now dbt marts with identical SQL, and the scoring formulas are pinned by the `tonight_vibe_scores` unit test. `gold.vibe_history` stays in Python (`log_vibe_snapshot.py`): it's an append-only log with a 15-minute cooldown, not change tracking, so a dbt snapshot (SCD2) is the wrong fit.

## 2026-12-14 — Accuracy Check for Text-to-SQL Agents
- **Context:** The Dispatcher's grounding check covers one fixed answer format. An AI analyst that writes its own SQL can return a number that looks right and isn't, and nothing in the output says which.
- **Decision:** `scripts/eval_agent.py` grades an agent on 20 golden questions by comparing query *results* with analyst-approved reference SQL (column names and extra columns ignored, numbers within 0.01 unless a question sets its own tolerance, order checked only for rankings). Business definitions live in `evals/definitions.md` and can be switched off with `--no-definitions` to measure what they add. Agent SQL runs on a read-only connection and must be a single SELECT/WITH. The LLM run is manual, not part of the hourly pipeline, because it costs API calls; pytest covers the grader and proves every reference query runs on the fixture DB.

## 2026-12-15 — Reasoning Check for Why and Forecast Questions
- **Context:** The text-to-SQL check only covers questions with one right number, and strong models pass nearly all of them. Practitioners report that agents break on "why" and "what's next" questions and on questions the data can't answer.
- **Decision:** `scripts/eval_reasoning.py` gives the agent a read-only `run_sql` tool and grades its written answers with a judge model against per-question checklists in `evals/reasoning_questions.yml`. The judge gets facts computed from the database at run time plus the real `lively_score` formula, so grading follows the data instead of a frozen answer. Checks are tagged accuracy, restraint or completeness. A check the judge skips or garbles counts as a fail. Judge grading is noisier than result comparison, so the report shows each verdict's reason for a human to review.
