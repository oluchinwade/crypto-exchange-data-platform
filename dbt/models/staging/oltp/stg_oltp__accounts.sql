-- Every account, primary and sub-account. A customer is a primary account: customer_key is
-- pseudonymised from the primary account id, so every sub-account rolls up to its owner.
-- created_at and updated_at are DATETIME in UTC (no zone), unlike the KYC vendor's naive
-- London time: same-looking text, different meaning.
with latest as (
    {{ batch_latest(source('oltp', 'accounts'), 'account_id') }}
),

current_keys as (
    {{ latest_keys(source('oltp', 'accounts_keys'), 'account_id') }}
)

select
    cast(a.account_id as bigint) as account_id,
    cast(nullif(a.primary_account_id, '') as bigint) as primary_account_id,
    coalesce(cast(nullif(a.primary_account_id, '') as bigint), cast(a.account_id as bigint))
        as customer_account_id,
    {{ pseudonymise("coalesce(nullif(a.primary_account_id, ''), a.account_id)") }} as customer_key,
    nullif(a.primary_account_id, '') is not null as is_sub_account,
    case cast(a.account_type_id as integer)
        when 1 then 'individual' when 2 then 'corporate' when 3 then 'internal'
        else 'unknown_' || a.account_type_id
    end as account_type,
    nullif(a.label, '') as label,
    cast(a.kyc_level_id as integer) as kyc_level_id,
    {{ utc_naive('a.kyc_level_changed_at') }} as kyc_level_changed_at,
    {{ to_bool('a.activated') }} as is_activated,
    cast(a.account_settings as json) ->> 'fiatCurrency' as settings_fiat_currency,
    cast(cast(a.account_settings as json) ->> 'twoFactor' as boolean) as two_factor_enabled,
    {{ utc_naive('a.created_at') }} as created_at,
    {{ utc_naive('a.updated_at') }} as updated_at,
    {{ utc_naive('a.deleted_at') }} as deleted_at,
    nullif(a.deleted_at, '') is not null as is_soft_deleted,
    k.account_id is null as is_hard_deleted
from latest as a
left join current_keys as k on k.account_id = cast(a.account_id as bigint)
