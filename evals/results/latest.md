# NYC Pulse analytics agent accuracy check

- Run at: 2026-12-14 22:23
- Agent: anthropic/claude-sonnet-5-5
- Database: `nyc_pulse.duckdb`

| Run | Score |
|---|---|
| With definitions | 20/20 correct (100%), definition traps 9/9 |
| Without definitions | 19/20 correct (95%), definition traps 8/9 |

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
| Is it wet out right now? | ✅ |
| What's the temperature right now? | ✅ |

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
| How many crashes have there been in our zones? | ❌ wrong |
| How many people were injured in crashes in the neighborhood? | ✅ |
| Which zone has the worst injury rate per crash? | ✅ |
| Which zone has had no crashes? | ✅ |
| How many crashes has each zone had? Include every zone. | ✅ |
| What share of crashes in our zones matched a weather record? | ✅ |
| How many crash records are outside the box or missing coordinates? | ✅ |
| Is it wet out right now? | ✅ |
| What's the temperature right now? | ✅ |

### Misses

**crashes_total**: How many crashes have there been in our zones?
- Why: expected 1 row(s), got 4
- Agent SQL: `SELECT zone, total_crashes, total_injured
FROM gold.zone_weather_crashes
ORDER BY total_crashes DESC`
- Expected: [[262]]
- Got: [["30th Ave / Broadway", 126, 77], ["Steinway / East Astoria", 93, 54], ["Queensboro / LIC", 35, 20], ["Ditmars / Waterfront", 8, 2]]
