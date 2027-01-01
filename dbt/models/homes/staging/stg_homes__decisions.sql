-- What the team decided about a building. The last line in the file wins.
select
    property_key,
    decision,
    note        as decision_note,
    decided_on
from {{ source('raw', 'decisions') }}
qualify row_number() over (partition by property_key order by line desc) = 1
