# NYC Pulse analytics agent accuracy check

- Run at: 2026-12-14 22:28
- Agent: anthropic/claude-haiku-5-5
- Database: `nyc_pulse.duckdb`

| Run | Score |
|---|---|
| With definitions | 19/20 correct (95%), definition traps 8/9 |
| Without definitions | 17/20 correct (85%), definition traps 8/9 |

## With definitions

| Question | Result |
|---|---|
| Which zone is the most lively right now? | ✅ |
| Which zone is the most chill right now? | ✅ |
| Rank every zone by lively score, highest first, with the score. | ✅ |
| How many zones have a chill score above 55? | ✅ |
| What's the gap between the most lively and the least lively zone's lively score? | ✅ |
| What's the average lively score across the neighborhood? | ✅ |
| How many 311 reports came from 30th Ave / Broadway? | ✅ |
| How many 311 reports were filed across the neighborhood in total? | ✅ |
| Which zones have more than 100 311 reports? | ✅ |
| What's the noise share in Ditmars / Waterfront? | ✅ |
| Show the noise share for every zone. | ✅ |
| How many crashes have there been in our zones? | ✅ |
| How many people were injured in crashes in the neighborhood? | ✅ |
| Which zone has the worst injury rate per crash? | ✅ |
| Which zone has had no crashes? | ✅ |
| How many crashes has each zone had? Include every zone. | ✅ |
| What share of crashes in our zones matched a weather record? | ✅ |
| How many crash records are outside the box or missing coordinates? | ✅ |
| Is it wet out right now? | ❌ wrong |
| What's the temperature right now? | ✅ |

### Misses

**wet_now**: Is it wet out right now?
- Why: expected 1 row(s), got 4
- Agent SQL: `SELECT zone, now_wet, now_temp_f
FROM gold.tonight_vibe
ORDER BY zone`
- Expected: [[true]]
- Got: [["30th Ave / Broadway", true, 60.3], ["Ditmars / Waterfront", true, 60.3], ["Queensboro / LIC", true, 60.3], ["Steinway / East Astoria", true, 60.3]]


## Without definitions

| Question | Result |
|---|---|
| Which zone is the most lively right now? | ✅ |
| Which zone is the most chill right now? | ✅ |
| Rank every zone by lively score, highest first, with the score. | ✅ |
| How many zones have a chill score above 55? | ✅ |
| What's the gap between the most lively and the least lively zone's lively score? | ✅ |
| What's the average lively score across the neighborhood? | ✅ |
| How many 311 reports came from 30th Ave / Broadway? | ✅ |
| How many 311 reports were filed across the neighborhood in total? | ✅ |
| Which zones have more than 100 311 reports? | ✅ |
| What's the noise share in Ditmars / Waterfront? | ✅ |
| Show the noise share for every zone. | ✅ |
| How many crashes have there been in our zones? | ✅ |
| How many people were injured in crashes in the neighborhood? | ✅ |
| Which zone has the worst injury rate per crash? | ✅ |
| Which zone has had no crashes? | ✅ |
| How many crashes has each zone had? Include every zone. | ✅ |
| What share of crashes in our zones matched a weather record? | ❌ wrong |
| How many crash records are outside the box or missing coordinates? | ⚠️ SQL error |
| Is it wet out right now? | ❌ wrong |
| What's the temperature right now? | ✅ |

### Misses

**weather_matched_share**: What share of crashes in our zones matched a weather record?
- Why: values don't match the reference answer
- Agent SQL: `SELECT
    SUM(weather_matched_crashes) AS matched_crashes,
    SUM(total_crashes) AS total_crashes,
    ROUND(100.0 * SUM(weather_matched_crashes) / NULLIF(SUM(total_crashes), 0), 2) AS matched_share_pct
FROM gold.zone_weather_crashes`
- Expected: [[0.04580152671755725]]
- Got: [[12, 262, 4.58]]

**unzoned_crashes**: How many crash records are outside the box or missing coordinates?
- Why: only SELECT/WITH queries are allowed
- Agent SQL: `-- Assumed study box (Astoria / Long Island City): lat 40.70 to 40.82, lon -74.00 to -73.85
SELECT COUNT(*) AS crashes_outside_box_or_missing_coords
FROM silver.crashes_clean
WHERE lat IS NULL
   OR lon IS NULL
   OR lat NOT BETWEEN 40.70 AND 40.82
   OR lon NOT BETWEEN -74.00 AND -73.85`
- Expected: [[0]]
- Got: []

**wet_now**: Is it wet out right now?
- Why: expected 1 row(s), got 4
- Agent SQL: `SELECT zone, now_wet, now_temp_f, feed_age_hours
FROM gold.tonight_vibe`
- Expected: [[true]]
- Got: [["30th Ave / Broadway", true, 60.3, 44.4], ["Steinway / East Astoria", true, 60.3, 44.8], ["Queensboro / LIC", true, 60.3, 47.8], ["Ditmars / Waterfront", true, 60.3, 45.4]]
