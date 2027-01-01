select
    series,
    observed_on,
    value,
    loaded_from
from {{ source('raw_rates', 'rate_context') }}
