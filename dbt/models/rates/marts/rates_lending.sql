-- The Fed asks banks each quarter whether they made it harder to get a loan on an apartment building
-- (5 units or more). Above 0: more banks tightened than eased. Below 0: more eased.
select
    observed_on as survey_date,
    value as net_pct_tightening,
    observed_on = max(observed_on) over () as is_latest
from {{ ref('stg_rates__context') }}
where series = 'SUBLPDRCSM'
