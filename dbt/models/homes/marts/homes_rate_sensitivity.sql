-- Joins two projects: what this week's mortgage rate does to each deal.
-- The desk underwrites at a fixed rate so verdicts do not move with the news;
-- this table shows how much that choice matters today.
with this_week as (
    select week_ending, rate_pct / 100 + {{ var('investor_rate_spread') }} / 100 as investor_rate
    from {{ ref('rates_weekly') }}
    where series = 'MORTGAGE30US' and is_latest
)

select
    d.property_key,
    d.deal_rank,
    d.verdict,
    w.week_ending                                                               as rate_week,
    d.interest_rate                                                             as underwriting_rate,
    round(w.investor_rate, 5)                                                   as current_rate,
    d.cash_flow_at_max,
    round((d.noi_today - d.max_offer * d.loan_to_value
           * {{ annual_debt_constant('w.investor_rate') }}) / 12)               as cash_flow_at_current_rate
from {{ ref('homes_deals') }} as d
cross join this_week as w
