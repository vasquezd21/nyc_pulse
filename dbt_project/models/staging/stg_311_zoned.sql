select
    complaint_id,
    created_at,
    complaint_type,
    descriptor,
    zip_code,
    lat,
    lon,
    {{ assign_zone('lat', 'lon', missing_label='Unknown') }} as zone,
    _ingested_at
from {{ ref('stg_311_complaints') }}
