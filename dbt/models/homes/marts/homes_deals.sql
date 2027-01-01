-- One row per building on the market today: what it earns, what we would pay, what to do.
with checklist as (
    select
        property_key,
        count(*) filter (where status = 'pass')                                  as checks_passed,
        count(*) filter (where status = 'warn')                                  as checks_to_watch,
        string_agg(check_name, ', ' order by position) filter (where status = 'fail')     as failed_checks,
        string_agg(check_name, ', ' order by position) filter (where status = 'unknown')  as open_checks,
        bool_or(status = 'fail' and caps_verdict)                                as is_capped,
        -- how much of this rests on facts: posted rent counts most, and a check done by hand counts too
        sum(case when check_name = 'Rent today' then 3 else 1 end) filter (
            where status != 'unknown' and check_name in (
                'Rent today', 'Bedrooms', 'Legal units', 'Condition', 'Street View', 'Sold prices nearby'))
                                                                                 as facts_known
    from {{ ref('homes_checks') }}
    group by property_key
),

verdicts as (
    select
        r.*,
        c.* exclude (property_key),
        -- a full tax bill is the last point, so 9 is the most
        coalesce(c.facts_known, 0) + (not r.tax_is_estimated)::int           as confidence_points,
        case
            when r.offer_to_ask >= {{ var('pursue_ratio') }} then 'Pursue'
            when r.offer_to_ask >= {{ var('low_offer_ratio') }} then 'Low offer'
            else 'Pass'
        end                                                                      as verdict_on_numbers
    from {{ ref('int_homes__returns') }} as r
    inner join checklist as c using (property_key)
),

capped as (
    select
        *,
        -- a guessed rent is not enough to pursue on, and neither is a failed check
        case when (is_capped or rent_is_assumed) and verdict_on_numbers = 'Pursue' then 'Low offer'
             else verdict_on_numbers end as verdict
    from verdicts
)

select
    row_number() over (
        -- what we already decided goes to the bottom, so the top is always what still needs a look
        order by team.decision is not null, case d.verdict when 'Pursue' then 1 when 'Low offer' then 2 else 3 end,
                 d.is_capped, d.offer_to_ask desc, d.confidence_points desc, d.property_key
    )                                                                            as deal_rank,
    d.property_key,
    d.run_date,
    team.decision,
    team.decision_note,
    team.decided_on,
    d.address,
    d.city,
    d.units,
    d.minutes_to_midtown,
    d.listed_on_sites,
    d.link,
    d.is_new,
    date_diff('day', d.listed_on, d.run_date)                                    as days_listed,
    d.asking_price,
    d.previous_price,
    round(d.price_cut_pct, 4)                                                    as price_cut_pct,
    d.verdict,
    d.verdict_on_numbers,
    d.max_offer,
    d.opening_offer,
    round(d.offer_to_ask, 4)                                                     as offer_to_ask,
    d.counts_on_upside,
    {{ round_down_offer('d.max_at_todays_rents') }}                              as max_as_it_is,
    {{ round_down_offer('d.max_at_market_rents') }}                              as max_if_renovated,
    round(d.current_rent)                                                        as current_rent,
    round(d.market_rent)                                                         as market_rent,
    d.rent_is_assumed,
    d.is_rent_controlled,
    d.rent_resets_when_empty,
    d.landlord_pays_heat,
    d.annual_tax,
    d.tax_is_estimated,
    round(d.tax_used)                                                            as tax_used,
    round(d.fixed_costs)                                                         as fixed_costs,
    round(d.renovation)                                                          as renovation,
    round(d.noi_today)                                                           as noi_today,
    round(d.cap_rate_at_ask, 4)                                                  as cap_rate_at_ask,
    round(d.cash_flow_at_ask)                                                    as cash_flow_at_ask,
    round(d.cash_flow_at_max)                                                    as cash_flow_at_max,
    round(d.cash_needed_at_max)                                                  as cash_needed_at_max,
    round(12 * d.cash_flow_at_max / d.cash_needed_at_max, 4)                     as cash_on_cash_at_max,
    ask.yearly_return                                                            as yearly_return_at_ask,
    ask.yearly_return_if_flat                                                    as yearly_return_at_ask_if_flat,
    best.yearly_return                                                           as yearly_return_at_max,
    best.yearly_return_if_flat                                                   as yearly_return_at_max_if_flat,
    {{ var('index_return') }}                                                    as index_return,
    {{ var('seller_waiting_days') }}                                             as seller_waiting_days,
    d.checks_passed,
    d.checks_to_watch,
    d.failed_checks,
    d.open_checks,
    d.confidence_points,
    case when d.confidence_points >= 7 then 'high' when d.confidence_points >= 4 then 'medium' else 'low' end as confidence,
    d.loan_to_value,
    d.interest_rate
from capped as d
left join {{ ref('stg_homes__decisions') }} as team on d.property_key = team.property_key
inner join {{ ref('int_homes__five_years') }} as ask
    on d.property_key = ask.property_key and ask.plan = 'asking'
left join {{ ref('int_homes__five_years') }} as best
    on d.property_key = best.property_key and best.plan = 'max'
