# NYC Pulse business definitions

These are the definitions an analyst would give a new teammate. The eval passes this file to the
agent as its "context layer". Run `scripts/eval_agent.py --no-definitions` to see how the agent
does without it.

## Zones
- There are exactly four zones: `30th Ave / Broadway`, `Steinway / East Astoria`,
  `Queensboro / LIC` and `Ditmars / Waterfront`. "Our zones", "Astoria/LIC" and "the
  neighborhood" all mean these four.
- `Outside Box`, `Missing Coords` and `Unknown` are data-quality labels, not zones. Leave them out
  of any count about the neighborhood unless the question asks about data quality.

## Scores
- "Lively" and "chill" always mean `lively_score` and `chill_score` in `gold.tonight_vibe`.
  "Most lively" is the highest `lively_score`; "most chill" is the highest `chill_score`.

## 311 activity
- "311 reports" for a zone is `gold.tonight_vibe.reports_311` (same as `gold.zone_pulse.total_reports`).
- "Noise share" always means the smoothed share, `gold.tonight_vibe.smoothed_noise_share`, never
  raw `noise_reports / reports_311`. Small zones would otherwise swing on a handful of calls.

## Crashes
- Crash and injury counts for the neighborhood come from `gold.zone_weather_crashes` or the
  `crashes` / `injured` columns of `gold.tonight_vibe`, which already exclude unzoned crashes.
  `silver.crashes_zoned` includes `Outside Box` and `Missing Coords` rows.
- A zone with no crashes has no row in `gold.zone_weather_crashes`; it shows `crashes = 0` in
  `gold.tonight_vibe`.
- "Injury rate" means `injury_per_crash`.

## Weather
- "Now", "right now" and "current" weather mean `now_temp_f` and `now_wet` in `gold.tonight_vibe`,
  which use the latest observed hour. `silver.weather_hourly` also holds forecast hours, so its
  newest row is not "now".

## How the scores are calculated
- lively_score = 55 + min(reports_311 × 0.08, 20) + 6 if smoothed_noise_share is between 0.14 and 0.26 (−4 if above 0.26) − injury_per_crash × 12 − 12 if wet now.
- chill_score = 68 − smoothed_noise_share × 40 − injury_per_crash × 15 + 6 if reports_311 < 80 − 10 if wet now.
- To explain a difference in scores, compute each term for each zone. Raw crash counts don't affect either score; injury_per_crash does.
