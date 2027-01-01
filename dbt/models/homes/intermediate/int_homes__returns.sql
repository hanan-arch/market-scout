-- What each building does at the asking price and at our maximum, and what happens when things go wrong.
with priced as (
    select
        *,
        {{ round_down_offer("max_offer * " ~ var('opening_offer_ratio')) }}      as opening_offer,
        max_offer / asking_price                                                 as offer_to_ask,
        noi_today / asking_price                                                 as cap_rate_at_ask,
        max_offer * loan_to_value * debt_constant                                as debt_at_max,
        -- cash to buy: same rule as int_homes__five_years. Renovation only where the price counts on it
        max_offer * (1 - loan_to_value + closing_cost_rate) + units * {{ var('repair_reserve_per_unit') }}
            + case when counts_on_upside then renovation else 0 end              as cash_needed_at_max,
        current_rent / units * (1 - {{ var('vacancy_rate') }}) * (1 - {{ var('management_rate') }})
                                                                                 as one_unit_of_rent
    from {{ ref('int_homes__offers') }}
)

select
    *,
    (noi_today - asking_price * loan_to_value * debt_constant) / 12              as cash_flow_at_ask,
    (noi_today - debt_at_max) / 12                                               as cash_flow_at_max,
    noi_today / nullif(debt_at_max, 0)                                           as debt_cover_at_max,
    (noi_today - debt_at_max) / 12 - one_unit_of_rent                            as cash_flow_one_unit_empty,
    (noi_today - max_offer * loan_to_value
        * {{ annual_debt_constant('(interest_rate + 0.01)') }}) / 12             as cash_flow_rate_up_1pt,
    (fixed_costs + debt_at_max)
        / (current_rent * 12 * (1 - {{ var('management_rate') }}))               as break_even_occupancy
from priced
