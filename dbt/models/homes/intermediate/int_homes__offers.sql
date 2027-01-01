-- The most we can pay. Solved backwards: start from the return we need, get the price.
--
-- With the default targets (7% cap rate, 6% cash-on-cash):
--   Cap rate test:       price <= NOI / 7%
--   Cash-on-cash test:   NOI - debt(price) >= 6% x cash(price)
--     debt(price) = price x LTV x k                       k = yearly payment per $1 of loan
--     cash(price) = price x (1 - LTV + closing) + units x (reserve + renovation)
--     so price   <= (NOI - 6% x upfront) / (LTV x k + 6% x (1 - LTV + closing))
with terms as (
    select
        *,
        {{ annual_debt_constant('interest_rate') }}                              as debt_constant,
        units * coalesce(listing_renovation_per_unit,
                         {{ var('renovation_per_unit') }})                       as renovation,
        units * ({{ var('repair_reserve_per_unit') }}
                 + coalesce(listing_renovation_per_unit, {{ var('renovation_per_unit') }})) as upfront_work,
        -- An old building under rent stabilization, with no rent posted: its legal rents can be a fraction of
        -- the market, so any price we worked out would be a guess. We do not make one.
        coalesce(is_rent_controlled and rule_is_for_old_buildings and rent_is_assumed, false) as legal_rent_unknown
    from {{ ref('int_homes__income') }}
),

limits as (
    select
        *,
        case when legal_rent_unknown then 0 else greatest(0, least(
            asking_price,
            noi_today / {{ var('target_cap_rate') }},
            (noi_today - {{ var('target_cash_on_cash') }} * upfront_work)
                / (loan_to_value * debt_constant
                   + {{ var('target_cash_on_cash') }} * (1 - loan_to_value + closing_cost_rate))
        )) end                                                                   as max_at_todays_rents,
        -- rent control removes the upside, so it gets no credit, unless a new tenant can pay market rent
        case when not legal_rent_unknown and (not is_rent_controlled or rent_resets_when_empty) then greatest(0, least(
            asking_price,
            (noi_market / {{ var('target_yield_on_cost') }} - renovation) / (1 + closing_cost_rate)
        )) end                                                                   as max_at_market_rents
    from terms
)

select
    *,
    coalesce(max_at_market_rents > max_at_todays_rents, false)                   as counts_on_upside,
    -- pay for half of the upside at most; the other half is our reward for the work
    -- and never far above what similar buildings nearby actually sold for, when we know it
    {{ round_down_offer(
        "least(
             case when max_at_market_rents > max_at_todays_rents
                  then (max_at_todays_rents + max_at_market_rents) / 2
                  else max_at_todays_rents end,
             coalesce(sold_price_nearby * " ~ var('sold_price_cap') ~ ", asking_price))"
    ) }}                                                                         as max_offer
from limits
