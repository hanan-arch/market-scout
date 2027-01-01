-- One row per building: what the public records say. source is null when we asked and found nothing.
select
    property_key,
    checked_on,
    source,
    legal_units,
    units_are_certain,
    violations,
    violations_hazardous,
    annual_tax,
    bought_on,
    bought_price
from {{ source('raw', 'public_records') }}
qualify row_number() over (partition by property_key order by checked_on desc) = 1
