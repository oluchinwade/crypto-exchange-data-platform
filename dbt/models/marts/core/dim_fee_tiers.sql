-- Fee tiers with full history (Type 2): one row per version, with the period it applied.
select
    {{ dbt_utils_surrogate_key(['tier_code', 'valid_from']) }} as fee_tier_version_key,
    *,
    valid_to is null as is_current
from {{ ref('int_fee_tier_history') }}
