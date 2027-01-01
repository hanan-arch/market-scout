-- A check that silently skips a building would look like a clean result.
select property_key, count(*) as checks_found
from {{ ref('homes_checks') }}
group by property_key
having count(*) != 18 or count(distinct check_name) != 18
