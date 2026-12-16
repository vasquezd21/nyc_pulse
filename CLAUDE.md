# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

NYC Pulse: a DuckDB medallion pipeline (bronze → silver → gold) that scores four Astoria/LIC zones for "lively" vs. "chill" tonight, plus a "Dispatcher" that turns the gold mart into a grounded recommendation. Data sources: NYC Open Data 311 (`erm2-nwe9`), NYPD collisions (`h9gi-nx95`), Open-Meteo weather. The reasons behind the modeling choices are in `DECISIONS.md`. Add a dated entry there when you change scoring or thresholds.

## Commands

Use the project venv (`.venv/`). Install dependencies with `pip install -r requirements.txt` (exact pins). `openai` is needed only for the LLM Dispatcher path.

- `python scripts/run_pipeline.py`: runs every ingest, `dbt build` (all silver and gold), snapshot, drift check, `dbt source freshness`, then pytest, in order, and stops at the first failing step
- Run one stage alone: `python scripts/ingest_311.py`, `ingest_crashes.py`, `ingest_weather.py`, `log_vibe_snapshot.py`, `check_drift.py`
- `.venv/bin/dbt build --project-dir dbt_project --profiles-dir dbt_project`: build the dbt models and run their data and unit tests. Run it from the repo root. Add `--select stg_weather_hourly` for one model, or use `dbt test --select <model>` for tests only.
- `.venv/bin/dbt docs generate --static --project-dir dbt_project --profiles-dir dbt_project`: docs site with lineage graph, written to `dbt_project/target/static_index.html` (single file, no server needed). After you add or rename models, regenerate it and update the README Mermaid diagram with `python scripts/render_lineage.py`. Downstream Python consumers are declared as dbt exposures in `models/exposures.yml`.
- `python -m pytest`: code tests on a synthetic fixture DB. They need no network and no real DB, but they do run dbt, so they take ~10s (`pytest.ini` adds `-m "not live and not data"`).
- `python -m pytest -m data`: data-quality checks on the real `nyc_pulse.duckdb`
- `python -m pytest -m live`: live API schema smoke tests (network)
- `python -m pytest tests/test_gold_logic.py::test_wet_weather_penalizes_both_scores`: run a single test
- `python scripts/eval_agent.py --compare`: accuracy check for a text-to-SQL agent on 20 golden questions (`evals/golden_questions.yml`), with and without `evals/definitions.md`. Needs `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`; `--provider reference` runs without one. If you change a gold table's columns or meaning, update the reference SQL and the definitions; `tests/test_agent_eval.py` fails if a reference query stops running on the fixture DB.
- `python scripts/eval_reasoning.py`: why/forecast/bluff-check questions graded by a judge model against checklists (`evals/reasoning_questions.yml`), scored on accuracy, restraint and completeness. Needs `ANTHROPIC_API_KEY`.
- `python scripts/dispatcher.py "Where's fun tonight?"`: deterministic brief. With `OPENAI_API_KEY` set it calls an LLM instead (model from `NYC_PULSE_MODEL`, default `gpt-4o-mini`).

Run all scripts from the repo root. They open `nyc_pulse.duckdb` by relative path.

**CI** (`.github/workflows/ci.yml`, repo `vasquezd21/nyc_pulse`): on push and PR it runs `dbt parse` plus the code tests. Weekly, and on manual dispatch, it runs `pytest -m live`. CI has no real DB, so the dbt data and unit tests and the `data` marker don't run there. Commit with the noreply address that's set in this repo's git config.

**Scheduled runs:** a launchd agent, `~/Library/LaunchAgents/com.nyc_pulse.pipeline.plist`, runs `run_pipeline.py` hourly and at login, and appends to `logs/pipeline.log`. The plist is not in the repo. Check it with `launchctl print gui/$(id -u)/com.nyc_pulse.pipeline`. Because of this agent, the DB may change under you, and a manual run may skip its snapshot because of the 15-minute cooldown.

## Architecture

**There are two kinds of tests.**
- **Code tests** (`test_gold_logic.py`, `test_dispatcher_eval.py`): `tests/conftest.py` builds a temporary DuckDB. It writes known `gold.zone_pulse`, `silver.crashes_zoned` and `silver.weather_hourly` rows, then runs the real dbt gold models (`zone_weather_crashes`, `tonight_vibe`) on that file through `NYC_PULSE_DB`, with dbt artifacts in a temp dir. Each `make_db(wet=..., feed_age_hours=...)` variant is built once per session and copied for each test. The Dispatcher tests unset `OPENAI_API_KEY`, so they never call the LLM. If you change scoring constants or formulas, update the dbt unit test `tonight_vibe_scores` in `models/marts/_marts.yml` and the expectations in `test_gold_logic.py`.
- **Data tests** (`test_gold_vibe.py`, marker `data`): they assert data-quality properties on whatever the last run left in the real `nyc_pulse.duckdb`, such as unique zones, no NaN scores and unique `collision_id`. Freshness has two tiers: `feed_age_hours` over 48 raises a pytest warning (normal weekend 311 lag), and only over 96 does the test fail. The same 48/96 thresholds are enforced on `bronze.nyc_311_raw` by `dbt source freshness`, which `run_pipeline.py` runs as its own step. `run_pipeline.py` runs both kinds (`-m "not live"`).

Data flow and table ownership. Python writes only bronze; dbt (`dbt_project/`) builds every silver and gold table except the snapshot history:
- `ingest_311.py` → `bronze.nyc_311_raw` only. dbt models build the rest: `stg_311_complaints` → `silver.nyc_311_clean`, `stg_311_zoned` → `silver.nyc_311_zoned`, and the mart `zone_pulse` → `gold.zone_pulse` (per-zone counts, noise counts, newest report).
- `ingest_crashes.py` → `bronze.crashes_raw` only, holding just the latest 250 collisions. `stg_crashes` → `silver.crashes_clean`. The **incremental** model `stg_crashes_zoned` → `silver.crashes_zoned` is **cumulative**: each run upserts the latest pull on `collision_id` (`delete+insert`) and skips a pull it has already merged. That table is the only copy of older crashes. The model sets `full_refresh=false`, so `--full-refresh` leaves it alone. Never drop or `CREATE OR REPLACE` it: that permanently loses history.
- `ingest_weather.py` → `bronze.weather_raw` only. dbt model `stg_weather_hourly` builds `silver.weather_hourly` from it.
- dbt marts `zone_weather_crashes` → `gold.zone_weather_crashes` (per-zone crash and injury totals from the crash history, joined to weather by `hour_ts`; weather covers only ~7 days, so most crashes don't match), and `tonight_vibe` → `gold.tonight_vibe` (zone_pulse + zone_weather_crashes + the latest *past* weather hour). The `lively_score`/`chill_score` formulas and the Bayesian noise smoothing `(noise+5)/(total+25)` are in `models/marts/tonight_vibe.sql`.
- `log_vibe_snapshot.py` (Python) → appends `gold.tonight_vibe` to `gold.vibe_history`, with a 15-minute cooldown
- `check_drift.py` → compares the two most recent `vibe_history` captures (read-only)

**dbt notes:**
- Each model publishes under the table name the pre-dbt Python used, so the Dispatcher and the snapshot scripts read the same tables as before. `generate_schema_name` makes `+schema: silver` mean `silver`, not `main_silver`, and `alias` maps `stg_weather_hourly` → `weather_hourly`.
- Tests live in `models/*/_*.yml`: data tests plus dbt unit tests with inline input rows. Singular tests are in `dbt_project/tests/`. In dbt v1 here, `--select test_type:unit` matches nothing; use `dbt test --select <model>`.
- `staging/` models materialize in schema `silver`, and `marts/` in `gold`.
- **Fresh DB:** dbt unit tests on the incremental crash model need `silver.crashes_zoned` to exist (they read its column types), so `run_pipeline.py` runs a one-time `dbt run --select +stg_crashes_zoned` when that table is missing. A plain `dbt build` on an empty DB fails on that unit test.
- To try risky dbt changes, especially to the incremental crash model, point dbt at a copy of the DB: `cp nyc_pulse.duckdb /tmp/x.duckdb && NYC_PULSE_DB=/tmp/x.duckdb .venv/bin/dbt build ...`.
- 311 source freshness measures the newest `created_date`, converted from New York local time, not our ingest time.
- The project uses **dbt-core v1 + dbt-duckdb, not dbt v2**. v2 bundles its own older DuckDB driver, which can't read this DB file written by `duckdb` 2.x. If you ever revisit v2, note that its DuckDB profile resolves relative `path`s from the working directory.

**Zoning:** the cutoffs live only in the dbt macro `dbt_project/macros/assign_zone.sql`. 311 uses it with an `Unknown` fallback, and crashes use it with `Missing Coords` / `Outside Box` (`outside_label`). The cutoffs are checked before the box, so a point just outside the box can still fall in a named zone. Changing the cutoffs only affects newly merged crashes, because stored crash history keeps its old zone. `ASTORIA_BOX` bounds the API queries.

**Failure fallback:** when the API request fails, all three ingests (311, crashes, weather) keep the cached bronze table and exit successfully, and dbt rebuilds from it. They only raise if there's no DB or no bronze table. The crash query has a hard-coded `crash_date >= '2026-06-01'` floor.

**Dispatcher grounding** (`scripts/dispatcher.py`): `fetch_tonight_context` reads `gold.tonight_vibe`. `recommend_tonight` builds the deterministic brief. `ask_dispatcher` tries the LLM, then runs `validate_grounding`, which requires that the answer mention at least one real zone, that any `lively=`/`chill=` values it cites match gold rows exactly, and that it include a caveat when `feed_age_hours > 24`. Any validation failure or exception falls back to the deterministic brief. The tests import it via `sys.path` insertion of `scripts/`. If you change the brief's `lively=X`/`chill=X` text format, the validator regex has to change with it.

The README is portfolio-facing and quotes test counts (dbt data and unit tests, pytest suites) and the lineage diagram. Update them when you add tests or models.
