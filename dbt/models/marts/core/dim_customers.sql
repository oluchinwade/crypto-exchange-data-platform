-- One row per customer (a primary account and its sub-accounts), pseudonymised. Internal
-- accounts (market maker, staff) are kept and flagged: every customer metric filters them.
with accounts as (
    select * from {{ ref('stg_oltp__accounts') }}
),

subs as (
    select
        customer_account_id,
        count(*) as sub_account_count
    from accounts where is_sub_account group by 1
),

referred as (
    select
        referred_customer_key as customer_key,
        min(referrer_customer_key) as referrer_customer_key
    from {{ ref('stg_oltp__referrals') }} group by 1
),

firsts as (
    select
        customer_key,
        min(cast(effective_at as date)) as first_deposit_date
    from {{ ref('int_money_movements') }}
    where direction = 'deposit' and status = 'completed'
    group by 1
),

first_trades as (
    select
        customer_key,
        min(trade_date) as first_trade_date
    from {{ ref('fct_trade_legs') }}
    where not is_busted
    group by 1
)

select
    a.customer_key,
    a.account_type,
    a.account_type = 'corporate' as is_corporate,
    i.internal_type is not null as is_internal,
    i.internal_type,
    p.region,
    p.residential_country,
    p.signup_channel,
    p.age_band_at_signup,
    p.fee_tier_code,
    p.status,
    p.status = 'closed' or p.is_soft_deleted or a.is_soft_deleted as is_closed,
    p.marketing_opt_in,
    coalesce(kl.name, 'unknown_' || a.kyc_level_id) as kyc_level,
    kyc.identity_status as kyc_identity_status,
    kyc.risk_rating as kyc_risk_rating,
    coalesce(s.sub_account_count, 0) as sub_account_count,
    r.customer_key is not null as was_referred,
    r.referrer_customer_key,
    coalesce(p.created_at, a.created_at) as created_at,
    cast(coalesce(p.created_at, a.created_at) as date) as signup_date,
    f.first_deposit_date,
    ft.first_trade_date
from accounts as a
left join {{ ref('stg_oltp__account_profiles') }} as p on p.account_id = a.account_id
left join {{ ref('stg_oltp__internal_accounts') }} as i on i.account_id = a.account_id
left join {{ ref('stg_oltp__lookups') }} as kl
    on kl.lookup_type = 'kyc_levels' and kl.id = a.kyc_level_id
left join {{ ref('int_customer_kyc') }} as kyc on kyc.account_id = a.account_id
left join subs as s on s.customer_account_id = a.account_id
left join referred as r on r.customer_key = a.customer_key
left join firsts as f on f.customer_key = a.customer_key
left join first_trades as ft on ft.customer_key = a.customer_key
where not a.is_sub_account
