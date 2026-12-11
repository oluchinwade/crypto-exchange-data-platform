-- Market maker and staff accounts. Their activity is real but is not customer activity, so
-- every customer metric excludes them.
with latest as (
    {{ latest_delivery(source('oltp', 'internal_accounts')) }}
)

select
    cast(account_id as bigint) as account_id,
    internal_type,
    {{ to_bool('is_staff') }} as is_staff
from latest
