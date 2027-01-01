-- The checklist every building goes through. One row per building and check.
--   pass / warn / fail   we looked, and this is the answer
--   unknown              nobody looked yet. Never shown as a pass
-- caps_verdict: when this check fails, the building cannot rate better than "Low offer".
with facts as (
    select
        r.*,
        date_diff('day', r.listed_on, r.run_date)                                as days_listed,
        r.market_rent * 12 / r.asking_price                                      as gross_yield,
        ask.yearly_return                                                        as ask_return,
        ask.yearly_return_if_flat                                                as ask_return_flat,
        best.yearly_return                                                       as max_return,
        best.yearly_return_if_flat                                               as max_return_flat,
        p.source                                                                 as record_source,
        p.legal_units,
        p.units_are_certain,
        p.violations,
        p.violations_hazardous,
        p.bought_on,
        p.bought_price
    from {{ ref('int_homes__returns') }} as r
    inner join {{ ref('int_homes__five_years') }} as ask
        on r.property_key = ask.property_key and ask.plan = 'asking'
    left join {{ ref('int_homes__five_years') }} as best
        on r.property_key = best.property_key and best.plan = 'max'
    left join {{ ref('stg_homes__public_records') }} as p
        on r.property_key = p.property_key
)

{{ check(1, 'Buy box', "'pass'", "units || ' units, ' || " ~ usd('asking_price') ~ " || ', ' || city") }}
union all
{{ check(2, 'First screen',
    "case when gross_yield >= " ~ var('min_gross_yield') ~ " then 'pass' else 'fail' end",
    "'Yearly rent at market is ' || " ~ pct('gross_yield') ~ " || ' of asking, we need ' || " ~ pct(var('min_gross_yield'))) }}
union all
{{ check(3, 'Bedrooms', "case when beds is null then 'unknown' else 'pass' end",
    "case when beds is null then 'Not stated: two per unit assumed' else beds || ' in the building, split evenly' end") }}
union all
{{ answered_by(4, 'Legal units',
    "case when legal_units is null then null when legal_units >= units then 'pass' when units_are_certain then 'fail' else 'warn' end",
    "case when legal_units is not null then record_source || ': ' || legal_units || ' legal units, the listing has ' || units end",
    'compare the certificate of occupancy with the listing', true) }}
union all
{{ hand_check(5, 'Condition', 'look at the photos: kitchens, baths, roof, boiler', true) }}
union all
{{ check(6, 'Rent today', "case when rent_is_assumed then 'unknown' else 'pass' end",
    usd('current_rent') ~ " || ' a month, ' || case when rent_is_assumed then 'assumed. Ask for the rent roll' else 'as posted' end") }}
union all
{{ check(7, 'Cash flow at our max',
    "case when max_offer = 0 or cash_flow_at_max <= 0 then 'fail' when debt_cover_at_max < " ~ var('min_debt_cover') ~ " then 'warn' else 'pass' end",
    "case when max_offer = 0 then 'No price works at these rents' else " ~ usd('cash_flow_at_max')
    ~ " || ' a month, income is ' || round(debt_cover_at_max, 2)::decimal(9, 2) || ' times the mortgage' end", true) }}
union all
{{ check(8, 'Stress test',
    "case when max_offer = 0 then 'fail' when least(cash_flow_one_unit_empty, cash_flow_rate_up_1pt) >= 0 then 'pass' else 'warn' end",
    "case when max_offer = 0 then 'No price works at these rents' else 'One unit empty all year: ' || "
    ~ usd('cash_flow_one_unit_empty') ~ " || ' a month. Rate one point higher: ' || " ~ usd('cash_flow_rate_up_1pt')
    ~ " || '. Breaks even at ' || round(100 * break_even_occupancy)::int || '% occupied' end") }}
union all
select f.property_key, 9 as position, 'Sold prices nearby' as check_name,
    coalesce(h.status, case when f.sold_price_nearby is null then 'unknown'
                            when f.sold_price_nearby < 0.9 * f.asking_price then 'warn' else 'pass' end) as status,
    coalesce(h.note, 'Similar buildings sold for about ' || {{ usd('f.sold_price_nearby') }},
        'Not checked yet: compare with what similar buildings sold for this year') as note,
    true as caps_verdict
from facts as f
left join {{ ref('stg_homes__hand_checks') }} as h
    on f.property_key = h.property_key and h.check_name = 'Sold prices nearby'
union all
{{ check(10, 'Fresh listing',
    "case when days_listed is null then 'unknown' when days_listed > " ~ var('max_days_listed') ~ " then 'fail' else 'pass' end",
    "coalesce(days_listed || ' days on the market', 'No listing date')", true) }}
union all
{{ check(11, 'Close to Manhattan',
    "case when minutes_to_midtown > " ~ var('max_minutes_to_midtown') ~ " then 'fail' else 'pass' end",
    "minutes_to_midtown || ' minutes to Midtown, our limit is " ~ var('max_minutes_to_midtown') ~ "'", true) }}
union all
{{ check(12, 'Rent control',
    "case when not is_rent_controlled then 'pass' when rent_resets_when_empty and not rent_is_assumed then 'warn' else 'fail' end",
    "case when not is_rent_controlled then 'Our list shows no limit for this size. Confirm with the town' "
    ~ "when legal_rent_unknown then 'Likely rent stabilized with low legal rents, and no rent is posted. Get the registered rents first' "
    ~ "when rent_resets_when_empty then city || ' limits yearly increases, and a new tenant can pay market rent' "
    ~ "else city || ' limits rent on buildings this size. See the registered rents first' end", true) }}
union all
{{ check(13, 'Rent after renovation',
    "case when not is_rent_controlled or rent_resets_when_empty then 'pass' when rent_after_work is null then 'unknown' else 'warn' end",
    "case when not is_rent_controlled or rent_resets_when_empty "
    ~ "then " ~ usd('market_rent') ~ " || ' a month at market, now ' || " ~ usd('current_rent')
    ~ " else coalesce(rent_after_work, 'Read the town rule on raising rent after work') || '. We count no increase' end") }}
union all
{{ answered_by(14, 'Open violations',
    "case when violations is null then null when violations_hazardous >= " ~ var('max_violations') ~ " then 'fail' when violations >= " ~ var('max_violations') ~ " or violations_hazardous > 0 then 'warn' else 'pass' end",
    "case when violations is not null then violations || ' open violations, ' || violations_hazardous || ' immediately hazardous' end",
    'look the address up with the city', true) }}
union all
{{ hand_check(15, 'Flood zone', 'look the address up on the FEMA flood map') }}
union all
{{ hand_check(16, 'Street View', 'look at the block: upkeep, empty buildings, traffic', true) }}
union all
{{ check(17, 'Seller', "case when price_cut_pct > 0 or days_listed >= " ~ var('seller_waiting_days') ~ " then 'pass' else 'unknown' end",
    "case when price_cut_pct > 0 then 'Cut the price ' || " ~ pct('price_cut_pct') ~ " || ' since we first saw it' "
    ~ "when days_listed >= " ~ var('seller_waiting_days') ~ " then 'Waiting ' || days_listed || ' days, so there is room to talk' "
    ~ "else 'No sign yet that they will move' end || coalesce('. Bought in ' || year(bought_on) "
    ~ "|| coalesce(' for ' || " ~ usd('bought_price') ~ ", ''), '')") }}
union all
{{ check(18, 'Beats an index fund',
    "case when ask_return_flat > " ~ var('index_return') ~ " then 'pass' when greatest(ask_return, max_return_flat) > "
    ~ var('index_return') ~ " then 'warn' else 'fail' end",
    "'Five years at asking: ' || " ~ pct('ask_return') ~ " || ' a year, ' || " ~ pct('ask_return_flat')
    ~ " || ' if prices stay flat' || coalesce('. At our max: ' || " ~ pct('max_return') ~ " || ', ' || " ~ pct('max_return_flat')
    ~ " || ' if flat', '') || '. Index fund: ' || " ~ pct(var('index_return'))) }}
