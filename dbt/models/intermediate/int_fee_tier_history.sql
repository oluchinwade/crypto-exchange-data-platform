-- Type 2 history for fee tiers, built from the nightly full snapshots (the table has no
-- timestamps, so there is nothing for a timestamp snapshot to use).
-- Limitation, by design of the source: a change is only known to have happened within
-- the extract window it first appears in.
with versions as (
    select
        t.*,
        b.window_start,
        b.extracted_through,
        md5(concat_ws(
            '|', tier_name, min_30d_volume_gbp, maker_fee_bps, taker_fee_bps,
            maker_rebate_bps
        )) as version_hash
    from {{ ref('stg_oltp__fee_tiers') }} as t
    inner join {{ source('oltp', 'batches') }} as b on b.batch_id = t._batch_id
),

changes as (
    select
        *,
        lag(version_hash) over (partition by tier_code order by _batch_id) as prev_hash,
        row_number() over (partition by tier_code order by _batch_id) as seen_number
    from versions
),

starts as (
    select
        *,
        case
            when seen_number = 1 then cast(window_start as timestamp)
            else cast(extracted_through as timestamp)
        end as valid_from
    from changes
    where prev_hash is null or prev_hash <> version_hash
),

last_seen as (
    select
        tier_code,
        max(_batch_id) as last_batch
    from versions group by 1
)

select
    s.tier_code,
    s.tier_name,
    s.min_30d_volume_gbp,
    s.maker_fee_bps,
    s.taker_fee_bps,
    s.maker_rebate_bps,
    s.valid_from,
    coalesce(
        lead(s.valid_from) over (partition by s.tier_code order by s.valid_from),
        case
            when l.last_batch < (select max(_batch_id) from versions)
                then (
                    select cast(min(extracted_through) as timestamp)
                    from {{ source('oltp', 'batches') }} where batch_id > l.last_batch
                )
        end
    ) as valid_to
from starts as s
inner join last_seen as l using (tier_code)
