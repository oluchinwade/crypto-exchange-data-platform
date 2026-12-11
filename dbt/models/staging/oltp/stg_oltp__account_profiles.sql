-- Customer profiles, pseudonymised. Direct identifiers (name, email, phone, date of birth,
-- address, national ID) stop here: they exist only in the restricted raw layer.
-- preferredFiatCurrencyId arrives in camelCase (an ORM default) and is renamed.
with latest as (
    {{ batch_latest(source('oltp', 'account_profiles'), 'profile_id') }}
),

current_keys as (
    {{ latest_keys(source('oltp', 'account_profiles_keys'), 'profile_id') }}
)

select
    cast(p.profile_id as bigint) as profile_id,
    cast(p.account_id as bigint) as account_id,
    {{ pseudonymise('p.account_id') }} as customer_key,
    {{ email_key('p.email') }} as email_key,
    p.region,
    nullif(p.residential_country, '') as residential_country,
    nullif(p.identity_issuing_country, '') as identity_issuing_country,
    p.signup_channel,
    p.fee_tier_code,
    p.status,
    cast(nullif(p.preferredfiatcurrencyid, '') as integer) as preferred_fiat_currency_id,
    case
        when date_diff('year', cast(p.date_of_birth as date), cast(cast(p.created_at as timestamptz) as date)) < 25 then '18-24'
        when date_diff('year', cast(p.date_of_birth as date), cast(cast(p.created_at as timestamptz) as date)) < 35 then '25-34'
        when date_diff('year', cast(p.date_of_birth as date), cast(cast(p.created_at as timestamptz) as date)) < 50 then '35-49'
        when date_diff('year', cast(p.date_of_birth as date), cast(cast(p.created_at as timestamptz) as date)) < 65 then '50-64'
        else '65+'
    end as age_band_at_signup,
    {{ to_bool(column_or_null(source('oltp', 'account_profiles'), 'marketing_opt_in')) }}
        as marketing_opt_in,
    {{ utc_ts('p.created_at') }} as created_at,
    {{ utc_ts('p.updated_at') }} as updated_at,
    {{ utc_ts('p.deleted_at') }} as deleted_at,
    nullif(p.deleted_at, '') is not null as is_soft_deleted,
    k.profile_id is null as is_hard_deleted
from latest as p
left join current_keys as k on k.profile_id = cast(p.profile_id as bigint)
