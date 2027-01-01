-- The itemized table must say the same as the numbers the offer came from.
select s.property_key, s.price_name
from {{ ref('homes_statement') }} as s
inner join {{ ref('int_homes__returns') }} as r using (property_key)
group by s.property_key, s.price_name, r.noi_today
having abs(max(s.yearly) filter (where s.position = 4) + max(s.yearly) filter (where s.position = 15) - r.noi_today) > 1
    or abs(sum(s.yearly) filter (where s.position between 5 and 14) - max(s.yearly) filter (where s.position = 15)) > 1
