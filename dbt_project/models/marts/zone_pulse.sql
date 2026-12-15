-- Per-zone 311 activity for the current pull; build_gold.py reads this.
select
    zone,
    count(*) as total_reports,
    count(*) filter (where lower(complaint_type) like '%noise%') as noise_reports,
    max(created_at) as latest_report_at,
    count(*) filter (where lat is null or lon is null) as missing_coords
from {{ ref('stg_311_zoned') }}
group by zone
order by total_reports desc
