with latest as (
    {{ latest_delivery(source('oltp', 'flyway_schema_history')) }}
)

select
    cast(installed_rank as integer) as installed_rank,
    cast(version as integer) as version,
    description,
    script,
    cast(checksum as bigint) as checksum,
    {{ utc_ts('installed_on') }} as installed_on,
    {{ to_bool('success') }} as success
from latest
