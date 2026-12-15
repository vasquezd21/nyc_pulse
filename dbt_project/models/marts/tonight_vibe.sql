{#
  The scoring mart the Dispatcher reads. Constants are documented in DECISIONS.md; the
  tonight_vibe_scores unit test pins them, so a formula change must update that test.
#}
with latest_wx as (
    -- Latest observed hour; weather_hourly also holds forecast hours, which must not count as "now".
    select temp_f, precipitation_mm, wind_kmh, is_wet
    from {{ ref('stg_weather_hourly') }}
    where hour_ts <= current_timestamp
    order by hour_ts desc
    limit 1
),

base as (
    select
        p.zone,
        p.total_reports as reports_311,
        p.noise_reports,
        -- Bayesian smoothing toward a 20% noise prior so small zones aren't over-penalized.
        round((p.noise_reports + 5.0) / (p.total_reports + 25.0), 2) as smoothed_noise_share,
        coalesce(c.total_crashes, 0) as crashes,
        coalesce(c.total_injured, 0) as injured,
        round(coalesce(c.total_injured, 0) * 1.0 / nullif(c.total_crashes, 0), 2) as injury_per_crash,
        round(w.temp_f, 1) as now_temp_f,
        w.is_wet as now_wet,
        round(extract(epoch from (current_timestamp - p.latest_report_at)) / 3600.0, 1) as feed_age_hours
    from {{ ref('zone_pulse') }} p
    left join {{ ref('zone_weather_crashes') }} c using (zone)
    cross join latest_wx w
)

select
    zone,
    reports_311,
    noise_reports,
    smoothed_noise_share,
    crashes,
    injured,
    injury_per_crash,
    now_temp_f,
    now_wet,
    feed_age_hours,
    round(
        55.0
        + least(reports_311 * 0.08, 20.0)
        + case
            when smoothed_noise_share between 0.14 and 0.26 then 6.0
            when smoothed_noise_share > 0.26 then -4.0
            else 0.0
          end
        - (coalesce(injury_per_crash, 0.0) * 12.0)
        - case when now_wet then 12.0 else 0.0 end,
        1
    ) as lively_score,
    round(
        68.0
        - (smoothed_noise_share * 40.0)
        - (coalesce(injury_per_crash, 0.0) * 15.0)
        + case when reports_311 < 80 then 6.0 else 0.0 end
        - case when now_wet then 10.0 else 0.0 end,
        1
    ) as chill_score
from base
order by lively_score desc
