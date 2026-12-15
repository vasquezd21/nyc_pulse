-- One row per hour; if an hour appears in more than one ingest, keep the latest.
select
    cast(time as timestamp) as hour_ts,
    cast(temperature_2m as double) as temp_f,
    cast(precipitation as double) as precipitation_mm,
    cast(wind_speed_10m as double) as wind_kmh,
    (coalesce(cast(precipitation as double), 0.0) > 0.0) as is_wet,
    _ingested_at
from {{ source('bronze', 'weather_raw') }}
qualify row_number() over (partition by time order by _ingested_at desc) = 1
