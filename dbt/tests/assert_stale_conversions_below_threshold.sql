{{ config(severity='warn', tags=['tier2', 'freshness']) }}
-- Tier 2. Warn when more than 25% of a day's conversions used a stale rate (more than 24
-- hours old). Weekend FX and long price feed outages trigger it, which is the point.
select
    entity,
    activity_date,
    sum(conversions) filter (where rate_freshness_bucket = 'stale') * 1.0
    / sum(conversions) as stale_share
from {{ ref('rpt_conversion_freshness') }}
where rate_type <> 'none'
group by all
having stale_share > 0.25
