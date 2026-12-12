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
