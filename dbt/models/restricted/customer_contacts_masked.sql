-- Contact details for operational use, masked by role. Analysts see masked values;
-- compliance and data protection see the real ones. On Snowflake this is a masking policy.
select
    customer_key,
    {{ mask_pii('first_name') }} as first_name,
    {{ mask_pii('last_name') }} as last_name,
    {{ mask_pii('email', 'email') }} as email,
    {{ mask_pii('phone', 'phone') }} as phone
from {{ ref('restricted_customer_pii') }}
