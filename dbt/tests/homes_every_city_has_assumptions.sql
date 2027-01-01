-- A town missing from the seed would silently drop its listings in the inner join.
select distinct l.city
from {{ ref('stg_homes__listings') }} as l
left join {{ ref('homes_markets') }} as m using (city)
where m.city is null
