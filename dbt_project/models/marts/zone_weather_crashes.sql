-- Per-zone structural crash baseline from the cumulative crash history. The weather match only
-- covers the ~7 days of Open-Meteo history we ingest, so most crashes have no weather row.
select
    c.zone,
    count(*) as total_crashes,
    sum(c.persons_injured) as total_injured,
    count(w.hour_ts) as weather_matched_crashes,
    count(*) filter (where w.is_wet) as wet_weather_crashes,
    round(avg(w.temp_f), 1) as avg_temp_f_at_crash
from {{ ref('stg_crashes_zoned') }} c
left join {{ ref('stg_weather_hourly') }} w using (hour_ts)
where c.zone not in ('Missing Coords', 'Outside Box')
group by c.zone
