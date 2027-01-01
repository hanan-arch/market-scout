-- The same building on a bad, a normal and a good year, at the asking price and at our maximum.
with cases as (
    select * from (values
        (1, 'Bad year', {{ var('bad_year_rent_factor') }}, {{ var('bad_year_cost_factor') }}, false),
        (2, 'Base', 1.0, 1.0, false),
        (3, 'Good year', 1.0, 1.0, true)
    ) as t (position, case_name, rent_factor, cost_factor, rents_raised)
),

prices as (
    select *, 'asking' as price_name, asking_price as price from {{ ref('int_homes__returns') }}
    union all
    select *, 'max', max_offer from {{ ref('int_homes__returns') }} where max_offer > 0
),

income as (
    select
        p.*,
        c.position,
        c.case_name,
        case
            when c.rents_raised and p.is_rent_controlled then p.current_rent * {{ var('rent_controlled_increase') }}
            when c.rents_raised then greatest(p.current_rent, p.market_rent)
            else p.current_rent * c.rent_factor
        end * 12 * (1 - {{ var('vacancy_rate') }}) * (1 - {{ var('management_rate') }})
            - p.fixed_costs * c.cost_factor                                      as noi
    from prices as p
    cross join cases as c
)

select
    property_key,
    price_name,
    position,
    case_name,
    round(noi)                                                                   as noi,
    round(noi / price, 4)                                                        as cap_rate,
    round((noi - price * loan_to_value * debt_constant) / 12)                    as cash_flow
from income
