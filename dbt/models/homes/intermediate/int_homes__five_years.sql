-- Buy, hold five years, sell. Is it better than leaving the same cash in an index fund?
--
-- Two plans, each with its own cash:
--   asking  pay the asking price and keep it as it is
--   max     pay our maximum. If that price counts on higher rents, pay for the renovation too:
--           year 1 at today's rents while the work is done, market rents from year 2
with plans as (
    select
        property_key, 'asking' as plan, asking_price as price, noi_today as noi_year_1, noi_today as noi_later,
        0 as renovation, units, loan_to_value, closing_cost_rate, interest_rate, debt_constant
    from {{ ref('int_homes__offers') }}
    union all
    select
        property_key, 'max', max_offer, noi_today, case when counts_on_upside then noi_market else noi_today end,
        case when counts_on_upside then renovation else 0 end,
        units, loan_to_value, closing_cost_rate, interest_rate, debt_constant
    from {{ ref('int_homes__offers') }}
    where max_offer > 0
),

money_in_and_out as (
    select
        *,
        price * (1 - loan_to_value + closing_cost_rate) + renovation
            + units * {{ var('repair_reserve_per_unit') }}                       as cash_in,
        noi_year_1
            + list_sum([noi_later * power(1 + {{ var('income_growth') }}, y) for y in [1, 2, 3, 4]])
            - 5 * price * loan_to_value * debt_constant                          as cash_flow,
        price * loan_to_value * {{ loan_left('interest_rate', 5) }}              as loan_left,
        renovation * {{ var('renovation_value_kept') }}                          as value_added
    from plans
),

results as (
    select
        *,
        cash_flow - loan_left + (1 - {{ var('selling_cost_rate') }})
            * (price * power(1 + {{ var('price_growth') }}, 5) + value_added)    as cash_out,
        cash_flow - loan_left + (1 - {{ var('selling_cost_rate') }})
            * (price + value_added)                                              as cash_out_if_flat
    from money_in_and_out
)

select
    property_key,
    plan,
    round(cash_in)                                                               as cash_in,
    round(cash_out)                                                              as cash_out,
    -- the yearly rate that turns cash_in into cash_out. Losing everything is -100%, not worse
    round(power(greatest(cash_out, 0) / cash_in, 0.2) - 1, 4)                    as yearly_return,
    round(power(greatest(cash_out_if_flat, 0) / cash_in, 0.2) - 1, 4)            as yearly_return_if_flat
from results
