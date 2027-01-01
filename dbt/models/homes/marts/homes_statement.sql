-- Every dollar in and out in a year, line by line, at the asking price and at our maximum.
-- The same numbers the offer is worked out from: a test checks the lines add up to the income we used.
with prices as (
    select *, 'asking' as price_name, asking_price as price from {{ ref('int_homes__returns') }}
    union all
    select *, 'max', max_offer from {{ ref('int_homes__returns') }} where max_offer > 0
),

amounts as (
    select
        p.property_key,
        p.price_name,
        p.price,
        p.current_rent * 12                                                     as rent,
        p.current_rent * 12 * {{ var('vacancy_rate') }}                         as vacancy,
        p.current_rent * 12 * (1 - {{ var('vacancy_rate') }}) * {{ var('management_rate') }} as management,
        p.tax_used * (1 + {{ var('tax_growth') }})                              as tax,
        p.units * e.insurance                                                   as insurance,
        p.units * e.water_sewer                                                 as water,
        case when p.landlord_pays_heat then p.units * e.heat else 0 end         as heat,
        p.units * e.repairs                                                     as repairs,
        p.units * e.common_electric                                             as electric,
        p.units * e.cleaning                                                    as cleaning,
        p.units * e.admin_legal                                                 as admin,
        p.units * e.reserves                                                    as reserves,
        p.fixed_costs,
        p.noi_today                                                             as noi,
        p.price * p.loan_to_value * p.debt_constant                             as mortgage,
        p.price * (1 - p.loan_to_value)                                         as down_payment,
        p.price * p.closing_cost_rate                                           as closing,
        -- same rule as int_homes__five_years: renovation only where the price counts on it
        p.units * {{ var('repair_reserve_per_unit') }}
            + case when p.price_name = 'max' and p.counts_on_upside then p.renovation else 0 end as work
    from prices as p
    inner join {{ ref('homes_expense_rates') }} as e
        on p.units between e.min_units and e.max_units
),

listed as (
    select
        *,
        -- whatever is left of the fixed costs is flood insurance
        fixed_costs - tax - insurance - water - heat - repairs - electric - cleaning - admin - reserves as flood
    from amounts
)

select l.property_key, l.price_name, t.position, t.line, t.kind,
    case t.position
        when 1 then l.rent
        when 2 then -l.vacancy
        when 3 then -l.management
        when 4 then l.rent - l.vacancy - l.management
        when 5 then -l.tax
        when 6 then -l.insurance
        when 7 then -l.water
        when 8 then -l.heat
        when 9 then -l.repairs
        when 10 then -l.electric
        when 11 then -l.cleaning
        when 12 then -l.admin
        when 13 then -l.reserves
        when 14 then -l.flood
        when 15 then -l.fixed_costs
        when 16 then l.noi
        when 17 then -l.mortgage
        when 18 then l.noi - l.mortgage
        when 19 then l.down_payment
        when 20 then l.closing
        when 21 then l.work
        when 22 then l.down_payment + l.closing + l.work
        -- returns are shares, not dollars
        when 23 then (l.noi - l.mortgage) / (l.down_payment + l.closing + l.work)
        when 24 then l.noi / l.price
    end                                                                         as yearly
from listed as l
cross join (
    select * from (values
        (1, 'Rent if every unit is let', 'money'), (2, 'Empty units', 'money'), (3, 'Management', 'money'),
        (4, 'Income', 'total'), (5, 'Property tax', 'money'), (6, 'Insurance', 'money'), (7, 'Water and sewer', 'money'),
        (8, 'Heat', 'money'), (9, 'Repairs', 'money'), (10, 'Shared electricity', 'money'), (11, 'Cleaning', 'money'),
        (12, 'Admin and legal', 'money'), (13, 'Reserves', 'money'), (14, 'Flood insurance', 'money'),
        (15, 'All expenses', 'total'), (16, 'Income after expenses', 'total'), (17, 'Mortgage payments', 'money'),
        (18, 'Cash flow', 'total'), (19, 'Down payment', 'once'), (20, 'Closing costs', 'once'),
        (21, 'Repair reserve, and renovation if the price counts on it', 'once'),
        (22, 'Cash to buy: down payment, closing, reserve, any renovation', 'once total'),
        (23, 'Cash-on-cash: cash flow for a year / cash to buy', 'percent'),
        (24, 'Cap rate: income after expenses / price', 'percent')
    ) as v (position, line, kind)
) as t
