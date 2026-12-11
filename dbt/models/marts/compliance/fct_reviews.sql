-- One row per compliance review: what was held, why, how long it took and the outcome.
-- The thing under review is found by its review_item_id on the rail it came from.
with subjects as (
    select
        review_item_id,
        'crypto_deposit' as subject_type,
        crypto_deposit_id as subject_id,
        account_id,
        currency_id,
        amount
    from {{ ref('stg_oltp__crypto_deposits') }} where review_item_id is not null
    union all
    select
        review_item_id,
        'crypto_withdrawal' as subject_type,
        crypto_withdrawal_id as subject_id,
        account_id,
        currency_id,
        amount
    from {{ ref('stg_oltp__crypto_withdrawals') }} where review_item_id is not null
    union all
    select
        review_item_id,
        'internal_transfer' as subject_type,
        transfer_id as subject_id,
        sender_account_id as account_id,
        currency_id,
        amount
    from {{ ref('stg_oltp__internal_transfers') }} where review_item_id is not null
),

flags as (
    select
        review_item_id,
        string_agg(flag, ', ' order by flag) as flags,
        count(*) as flag_count
    from {{ ref('stg_oltp__review_flags') }} group by 1
),

decisions as (
    select
        review_item_id,
        min(changed_at) filter (where new_review_status_id in (2, 3)) as decided_at,
        arg_max(updated_by, changed_at) as decided_by,
        count(*) as status_changes
    from {{ ref('stg_oltp__review_audits') }} group by 1
)

select
    r.review_item_id,
    coalesce(t.name, r.review_item_type_name) as review_type,
    coalesce(st.name, 'unknown_' || r.review_status_id) as review_status,
    s.subject_type,
    s.subject_id,
    a.customer_key,
    cur.currency_code,
    s.amount,
    f.flags,
    coalesce(f.flag_count, 0) as flag_count,
    r.opened_at,
    d.decided_at,
    d.decided_by is not null as has_named_reviewer,
    date_diff('minute', r.opened_at, d.decided_at) as minutes_to_decision,
    cast(r.opened_at as date) as review_date
from {{ ref('stg_oltp__review_items') }} as r
left join {{ ref('stg_oltp__lookups') }} as st
    on st.lookup_type = 'review_statuses' and st.id = r.review_status_id
left join (
    select distinct
        review_item_type_id as id,
        review_item_type_name as name
    from {{ ref('stg_oltp__review_items') }}
) as t
    on t.id = r.review_item_type_id
left join subjects as s on s.review_item_id = r.review_item_id
left join {{ ref('int_accounts') }} as a on a.account_id = s.account_id
left join {{ ref('int_currencies') }} as cur on cur.currency_id = s.currency_id
left join flags as f on f.review_item_id = r.review_item_id
left join decisions as d on d.review_item_id = r.review_item_id
