-- The promise behind every offer without rent upside: at our max, the building clears 6%
-- cash-on-cash and a 7% cap rate. Returns the deals that break it, so it should be empty.
select d.property_key, d.max_offer, d.cash_on_cash_at_max, d.noi_today
from {{ ref('homes_deals') }} as d
inner join {{ ref('int_homes__offers') }} as o using (property_key)
where d.max_offer > 0
  and d.max_offer <= o.max_at_todays_rents
  and (d.cash_on_cash_at_max < {{ var('target_cash_on_cash') }} - 0.0001
       or d.noi_today / d.max_offer < {{ var('target_cap_rate') }} - 0.0001)
