-- Typed, deduplicated 311 complaints from the latest Socrata pull.
select distinct
    cast(unique_key as varchar) as complaint_id,
    try_cast(created_date as timestamp) as created_at,
    coalesce(nullif(trim(complaint_type), ''), 'Unspecified') as complaint_type,
    nullif(trim(descriptor), '') as descriptor,
    nullif(trim(incident_zip), '') as zip_code,
    try_cast(latitude as double) as lat,
    try_cast(longitude as double) as lon,
    _ingested_at
from {{ source('bronze', 'nyc_311_raw') }}
where unique_key is not null
