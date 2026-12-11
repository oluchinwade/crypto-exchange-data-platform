-- CRM contacts without the PII. Matching to customers uses email_key (salted hash of the
-- normalised email), because the CRM's customer id is often blank and emails differ in case.
select
    cast(hs_object_id as bigint) as crm_contact_id,
    {{ email_key('email') }} as email_key,
    try_cast(nullif(exchange_customer_id, '') as bigint) as customer_account_id,
    lifecyclestage as lifecycle_stage,
    nullif(hs_lead_status, '') as lead_status,
    hubspot_owner_id as owner_id,
    {{ utc_ts('createdate') }} as created_at,
    {{ utc_ts('lastmodifieddate') }} as modified_at
from {{ source('saas', 'crm_contacts') }}
qualify row_number() over (partition by hs_object_id order by _loaded_at desc) = 1
