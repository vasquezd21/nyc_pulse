-- Fails (returns rows) on NaN/NULL scores or scores outside the plausible 0-120 band.
select * from {{ ref('tonight_vibe') }}
where lively_score is null or chill_score is null
   or isnan(lively_score) or isnan(chill_score)
   or lively_score not between 0 and 120
   or chill_score not between 0 and 120
