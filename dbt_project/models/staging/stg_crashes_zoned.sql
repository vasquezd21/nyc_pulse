{#
  Cumulative crash history. bronze.crashes_raw only holds the latest ~250 collisions, so this table
  is the only place older crashes survive. Each run upserts the latest pull on collision_id
  (NYPD revises records, e.g. injury counts), and full_refresh is disabled so a
  `dbt build --full-refresh` cannot rebuild it from one pull and silently drop history.
#}
{{
    config(
        materialized='incremental',
        unique_key='collision_id',
        incremental_strategy='delete+insert',
        on_schema_change='fail',
        full_refresh=false,
        alias='crashes_zoned'
    )
}}

select
    collision_id,
    crash_at,
    hour_ts,
    borough,
    zip_code,
    lat,
    lon,
    {{ assign_zone('lat', 'lon', missing_label='Missing Coords', outside_label='Outside Box') }} as zone,
    persons_injured,
    persons_killed,
    factor_1,
    vehicle_1,
    _ingested_at
from {{ ref('stg_crashes') }}
{% if is_incremental() %}
-- Skip a bronze pull we've already merged (e.g. the API failed and bronze still holds the
-- previous pull). _ingested_at is a UTC ISO-8601 string, so string order is time order.
-- coalesce: if the table is ever empty, max() is NULL and `> NULL` would silently merge nothing.
where _ingested_at > (select coalesce(max(_ingested_at), '') from {{ this }})
{% endif %}
