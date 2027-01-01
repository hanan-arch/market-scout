-- One row per building and check. The last line in the file wins.
select
    property_key,
    check_name,
    status,
    note
from {{ source('raw', 'hand_checks') }}
qualify row_number() over (partition by property_key, check_name order by line desc) = 1
