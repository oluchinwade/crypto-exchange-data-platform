-- The only model that exposes direct personal data. It lives in the restricted schema,
-- which on Snowflake only the compliance and data protection roles can read (Terraform,
-- Phase 11). Used for customer contact by operations and by the erasure workflow.
with latest as (
    {{ batch_latest(source('oltp', 'account_profiles'), 'profile_id') }}
)

select
    cast(account_id as bigint) as customer_account_id,
    {{ pseudonymise('account_id') }} as customer_key,
    first_name,
    last_name,
    email,
    phone,
    cast(nullif(date_of_birth, '') as date) as date_of_birth,
    address_line_1,
    city,
    postcode,
    national_id
from latest
