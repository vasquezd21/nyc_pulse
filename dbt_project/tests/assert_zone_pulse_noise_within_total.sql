-- Fails (returns rows) if any zone has more noise reports than total reports.
select * from {{ ref('zone_pulse') }}
where noise_reports < 0 or noise_reports > total_reports
