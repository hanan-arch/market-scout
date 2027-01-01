select d.property_key, c.check_name
from {{ ref('homes_deals') }} as d
inner join {{ ref('homes_checks') }} as c using (property_key)
where d.verdict = 'Pursue' and c.status = 'fail' and c.caps_verdict
