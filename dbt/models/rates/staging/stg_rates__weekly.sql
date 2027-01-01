-- Rates are dated Thursday, or Wednesday before a holiday. survey_week is the Monday of that week,
-- so two surveys can be compared by week without caring which day they came out.
select
    series,
    week_ending,
    cast(date_trunc('week', week_ending) as date) as survey_week,
    rate_pct,
    loaded_from
from {{ source('raw_rates', 'mortgage_rates') }}
