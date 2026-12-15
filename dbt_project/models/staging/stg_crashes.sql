-- Typed NYPD collisions from the latest pull, one row per collision_id.
with parsed as (
    select
        cast(collision_id as varchar) as collision_id,
        try_cast(
            strptime(
                substr(cast(crash_date as varchar), 1, 10) || ' ' || trim(coalesce(cast(crash_time as varchar), '00:00')),
                ['%Y-%m-%d %H:%M', '%Y-%m-%d %H:%M:%S']
            ) as timestamp
        ) as crash_at,
        nullif(trim(borough), '') as borough,
        nullif(trim(zip_code), '') as zip_code,
        try_cast(latitude as double) as lat,
        try_cast(longitude as double) as lon,
        coalesce(try_cast(number_of_persons_injured as integer), 0) as persons_injured,
        coalesce(try_cast(number_of_persons_killed as integer), 0) as persons_killed,
        nullif(trim(contributing_factor_vehicle_1), '') as factor_1,
        nullif(trim(vehicle_type_code1), '') as vehicle_1,
        _ingested_at
    from {{ source('bronze', 'crashes_raw') }}
    where collision_id is not null
)

select
    collision_id,
    crash_at,
    date_trunc('hour', crash_at) as hour_ts,
    borough,
    zip_code,
    lat,
    lon,
    persons_injured,
    persons_killed,
    factor_1,
    vehicle_1,
    _ingested_at
from parsed
qualify row_number() over (partition by collision_id order by crash_at desc nulls last) = 1
