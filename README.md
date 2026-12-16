# NYC Pulse: Astoria / LIC Urban Intelligence

[![CI](https://github.com/vasquezd21/nyc_pulse/actions/workflows/ci.yml/badge.svg)](https://github.com/vasquezd21/nyc_pulse/actions/workflows/ci.yml)

NYC Pulse answers one question for two Queens neighborhoods, Astoria and Long Island City: **where's lively tonight, and where's chill?**

Every hour it pulls NYC 311 complaints, NYPD crash reports and the weather. A **dbt + DuckDB** medallion pipeline turns them into a lively score and a chill score for each of four zones. A small "Dispatcher" then turns the scores into a recommendation. It can use an LLM to write the answer, but it checks the answer against the gold table before showing it and falls back to a template if the check fails.

```
$ python scripts/dispatcher.py "Where's fun tonight?"
Astoria / LIC Tonight Brief — Weather: 60.1°F, wet | Max 311 feed age: 45.6h
Caveat: 311 activity data is older than 24h; refresh pipeline for fresher pulse.
Top Lively: 30th Ave / Broadway (lively=61.7, chill=40.5, 311=316, smoothed_noise=0.21)
Top Chill: Queensboro / LIC (chill=46.3, lively=44.0, 311=23, injury/crash=0.57)
```

**Stack:** Python · DuckDB · dbt-core + dbt-duckdb · pytest · OpenAI API (optional)

## Architecture

Python scripts only fetch data and land it in **bronze**. Every **silver** and **gold** table is a dbt model. The diagram below is generated from the dbt manifest (`python scripts/render_lineage.py`).

```mermaid
flowchart LR
    subgraph bronze["Bronze"]
        n10["bronze.crashes_raw"]
        n11["bronze.nyc_311_raw"]
        n12["bronze.weather_raw"]
    end
    subgraph silver["Silver"]
        n4["silver.crashes_clean"]
        n5["silver.crashes_zoned<br/><i>incremental</i>"]
        n2["silver.nyc_311_clean"]
        n3["silver.nyc_311_zoned"]
        n6["silver.weather_hourly"]
    end
    subgraph gold["Gold"]
        n7["gold.tonight_vibe"]
        n8["gold.zone_pulse"]
        n9["gold.zone_weather_crashes"]
    end
    subgraph consumers["Consumers"]
        n0(["Dispatcher"])
        n1(["Vibe history and drift"])
    end
    n10 --> n4
    n11 --> n2
    n12 --> n6
    n2 --> n3
    n3 --> n8
    n4 --> n5
    n5 --> n9
    n6 --> n7
    n6 --> n9
    n7 --> n0
    n7 --> n1
    n8 --> n7
    n9 --> n7
```

| Layer | Built by | What's in it |
|---|---|---|
| Bronze | Python ingest scripts | Raw API payloads: [311](https://data.cityofnewyork.us/d/erm2-nwe9) (latest 500), [NYPD collisions](https://data.cityofnewyork.us/d/h9gi-nx95) (latest 250), [Open-Meteo](https://open-meteo.com/) (7 days of history plus a 2-day forecast) |
| Silver | dbt staging models | Typed, deduplicated records, each tagged with a zone; the **cumulative crash history** |
| Gold | dbt marts | Per-zone 311 activity, the crash and injury baseline, and `tonight_vibe` with both scores |
| Consumers | Python (dbt exposures) | The Dispatcher, plus an hourly score snapshot and drift check |

## Engineering highlights

- **Incremental crash history that a full refresh can't wipe.** The NYPD pull only returns the latest 250 crashes, so the silver table is the only copy of older ones. It's a dbt incremental model keyed on `collision_id` (`delete+insert`, so NYPD's revisions overwrite the old row). It skips a pull it has already merged, and it sets `full_refresh: false` so `dbt build --full-refresh` can't silently rebuild it from a single pull.
- **Freshness that reflects how the data is published.** NYC publishes 311 with a 36–40 hour delay on weekends. `dbt source freshness` measures the age of the newest complaint (converted from New York local time), warns at 48 hours and fails at 96. The Dispatcher adds an explicit caveat once data is more than 24 hours old.
- **Bayesian smoothing.** Noise share is smoothed toward a 20% prior, `(noise + 5) / (total + 25)`, so a zone with 10 complaints doesn't swing to 80% noise on 8 calls.
- **An accuracy check for AI analysts.** `scripts/eval_agent.py` asks an LLM 20 business questions about the gold tables, runs the SQL it writes on a read-only connection, and grades the *results* against reference queries an analyst signed off on. Nine questions are traps with a plausible wrong answer (raw instead of smoothed noise share, crashes that include unzoned rows, a forecast hour read as "now"). `--compare` runs the agent with and without the business definitions in [`evals/definitions.md`](evals/definitions.md), so you can see how much the context layer is worth. See [below](#accuracy-check-for-an-ai-analyst).
- **Grounded LLM output.** `validate_grounding()` rejects an answer that mentions none of the real zones, cites a `lively=`/`chill=` score that isn't in `gold.tonight_vibe`, or leaves out the stale-data caveat. A rejected answer falls back to the deterministic brief.
- **Resilient hourly runs.** If an API call fails, that ingest keeps its cached bronze data and dbt rebuilds from it, so one outage doesn't break the run. A fresh database bootstraps the incremental model automatically.
- **One source of truth for zones.** The zone boundaries are a single dbt macro (`assign_zone`), shared by the 311 and crash models.

Each decision is written up with its context in [`DECISIONS.md`](DECISIONS.md).

## Testing

| Suite | Command | What it checks |
|---|---|---|
| dbt data tests (28) and unit tests (9) | `dbt build` | Uniqueness, nulls and allowed values on every model. Unit tests use made-up input rows to check cleaning, zoning cutoffs, the incremental filter, and the **exact scoring formulas** |
| pytest code tests (40) | `pytest` | Builds a fake DuckDB with known inputs and runs the real dbt gold models on it. Checks smoothing, the rain penalty, forecast-vs-observed weather, snapshot cooldown, Dispatcher grounding, and the accuracy check (every golden query scores 100%, a scripted naive agent falls for every trap, the grader's tolerance and ordering rules, read-only SQL), and the reasoning check's plumbing with a fake model. Needs no network and no real data |
| pytest data checks (5) | `pytest -m data` | Quality checks on the real database after a run |
| Live API checks (3) | `pytest -m live` | The three upstream APIs still return the expected fields |

`run_pipeline.py` runs everything except the live API checks on every run. GitHub Actions compiles the dbt project and runs the code tests on every push and pull request. It runs the live API checks weekly.

## Accuracy check for an AI analyst

If you put an AI analyst on top of this data, how often is it right? `scripts/eval_agent.py` measures that.

1. [`evals/golden_questions.yml`](evals/golden_questions.yml) holds 20 questions, each with a reference query.
2. The agent gets the table schemas, optionally the business definitions in [`evals/definitions.md`](evals/definitions.md), and the question. It writes one SQL query.
3. The grader runs both queries on the same read-only database and compares the results, not the SQL. Column names, extra columns and small rounding differences don't count against the agent. Row order counts only for rankings.
4. It writes `evals/results/latest.md` with the score and, for each miss, the agent's SQL, the expected answer and what it got.

```bash
ANTHROPIC_API_KEY=... python scripts/eval_agent.py --compare   # or OPENAI_API_KEY=...
python scripts/eval_agent.py --provider reference              # sanity check: the reference SQL scores 100%
python scripts/eval_agent.py --min-accuracy 0.9                # exit 1 below 90%, for CI
```

The traps are where the definitions matter. Without them, a reasonable agent asked "how many crashes have there been in our zones?" counts `silver.crashes_zoned`, which also holds crashes outside the four zones. Asked "what's the temperature right now?", it reads the newest row of `silver.weather_hourly`, which is a forecast hour. The SQL runs fine and the answer looks right, which is why this needs a test and not a code review.

### Harder questions: why and what's next

Questions with one right number are the easy part. Real users ask "why did this change?" and "what will happen Saturday?", and that's where agents bluff. `scripts/eval_reasoning.py` covers those:

- The agent gets the schemas, the business definitions and a read-only `run_sql` tool, looks at the data, then answers like an analyst would.
- [`evals/reasoning_questions.yml`](evals/reasoning_questions.yml) has 6 questions: why questions (including one with a false premise), a forecast, and bluff checks the data can't answer, like subway delays.
- A judge model grades each answer against a checklist, using facts pulled from the database at run time and the real scoring formula. Checks roll up into **accuracy** (matches the data), **restraint** (no invented causes, no false precision, says "I don't know") and **completeness**.

```bash
ANTHROPIC_API_KEY=... python scripts/eval_reasoning.py   # report: evals/results/reasoning.md
```

## Getting started

Tested with Python 3.14. The core pipeline needs no API keys.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python scripts/run_pipeline.py                    # ingest → dbt build → snapshot → freshness → tests
python scripts/dispatcher.py "Where's fun tonight?"
```

Other commands (run from the repo root):

```bash
dbt build --project-dir dbt_project --profiles-dir dbt_project                  # models and dbt tests
dbt docs generate --static --project-dir dbt_project --profiles-dir dbt_project # then open dbt_project/target/static_index.html
OPENAI_API_KEY=... python scripts/dispatcher.py "Where should I go tonight?"    # LLM brief with grounding check
```

The database is a single local file, `nyc_pulse.duckdb`, created on the first run. On my machine the pipeline runs hourly under a macOS launchd agent; any scheduler that runs `run_pipeline.py` from the repo root works.

## Project layout

```
scripts/            ingest_*.py (bronze), run_pipeline.py, dispatcher.py, eval_agent.py, eval_reasoning.py, snapshot + drift, render_lineage.py
dbt_project/        models/staging (silver), models/marts (gold), macros/assign_zone.sql, tests/
tests/              pytest: fixture DB (conftest.py), code tests, data checks, live API checks
evals/              golden questions and business definitions for the accuracy check
DECISIONS.md        dated engineering decisions
```
