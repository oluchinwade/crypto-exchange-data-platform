-- Business customers. Company name and registration number can identify a sole trader, so
-- they stay in the restricted layer; only descriptive attributes pass through.
select
    cast(corporate_id as bigint) as corporate_id,
    cast(account_id as bigint) as account_id,
    {{ pseudonymise('account_id') }} as customer_key,
    company_type,
    nullif(purpose, '') as purpose,
    nullif(nature_of_business, '') as nature_of_business,
    country_of_registration,
    nullif(source_of_wealth, '') as source_of_wealth,
    nullif(source_of_funds, '') as source_of_funds,
    {{ utc_ts('created_at') }} as created_at
from {{ source('oltp', 'corporates') }}
qualify row_number() over (partition by corporate_id order by _loaded_at desc) = 1
