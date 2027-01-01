-- No posted or confirmed rent means the numbers rest on a guess.
select property_key
from {{ ref('homes_deals') }}
where verdict = 'Pursue' and rent_is_assumed
