-- The table, the card and the five year result must rest on the same cash to buy.
select s.property_key, s.price_name, s.yearly as in_table, f.cash_in as in_five_years
from {{ ref('homes_statement') }} as s
inner join {{ ref('int_homes__five_years') }} as f
    on s.property_key = f.property_key and s.price_name = f.plan
where s.position = 22 and abs(s.yearly - f.cash_in) > 1
union all
select d.property_key, 'max', d.cash_needed_at_max, f.cash_in
from {{ ref('homes_deals') }} as d
inner join {{ ref('int_homes__five_years') }} as f on d.property_key = f.property_key and f.plan = 'max'
where abs(d.cash_needed_at_max - f.cash_in) > 1
