-- Rent in, costs out: net operating income (NOI) at today's rents and at market rents.
with rents as (
    select
        c.*,
        m.minutes_to_midtown,
        -- A bill far below what the town usually charges is a partial year or a tax break that ends.
        coalesce(c.annual_tax, 0) < {{ var('partial_tax_ratio') }} * c.asking_price * m.tax_rate
                                                              as tax_is_estimated,
        c.asking_price * m.tax_rate                           as usual_tax,
        -- covered when big enough and, where the rule is only for old buildings, not known to be newer
        coalesce(c.units >= m.rent_control_min_units, false)
            and coalesce(c.year_built < m.rent_control_built_before, true)      as is_rent_controlled,
        coalesce(m.rent_resets_when_empty, false)             as rent_resets_when_empty,
        m.rent_control_built_before is not null               as rule_is_for_old_buildings,
        m.rent_after_work,
        m.records                                             as records_office,
        -- The source's own estimate for this building wins. Else: bedrooms split evenly across units, two per
        -- unit when the site does not say, at the town's usual rent.
        coalesce(c.listing_market_rent, case least(4, round(coalesce(c.beds / c.units::double, 2)))
            when 0 then m.rent_0br
            when 1 then m.rent_1br
            when 2 then m.rent_2br
            when 3 then m.rent_3br
            else m.rent_4br
        end * c.units)                                        as market_rent
    from {{ ref('int_homes__current_listings') }} as c
    inner join {{ ref('homes_markets') }} as m using (city)
),

-- the listing's tax bill, or the one on record
bills as (
    select
        r.* exclude (annual_tax, tax_is_estimated),
        coalesce(r.annual_tax, p.annual_tax)                                      as annual_tax,
        coalesce(coalesce(r.annual_tax, p.annual_tax), 0)
            < {{ var('partial_tax_ratio') }} * r.usual_tax                        as tax_is_estimated
    from rents as r
    left join {{ ref('stg_homes__public_records') }} as p on r.property_key = p.property_key
),

costs as (
    select
        r.*,
        coalesce(r.posted_rent, r.market_rent * {{ var('unposted_rent_ratio') }}) as current_rent,
        r.posted_rent is null                                                     as rent_is_assumed,
        e.loan_to_value,
        e.interest_rate,
        e.closing_cost_rate,
        case when r.tax_is_estimated then r.usual_tax else r.annual_tax end                as tax_used,
        case when r.tax_is_estimated then r.usual_tax else r.annual_tax end * (1 + {{ var('tax_growth') }})
            + r.units * (
                e.insurance + e.water_sewer + e.repairs + e.common_electric
                + e.cleaning + e.admin_legal + e.reserves
                + case when r.landlord_pays_heat then e.heat else 0 end
            )
            + case when flood.status = 'fail' then {{ var('flood_insurance') }} else 0 end   as fixed_costs
    from bills as r
    inner join {{ ref('homes_expense_rates') }} as e
        on r.units between e.min_units and e.max_units
    -- a building in a flood zone pays for flood insurance
    left join {{ ref('stg_homes__hand_checks') }} as flood
        on r.property_key = flood.property_key and flood.check_name = 'Flood zone'
)

select
    *,
    current_rent * 12 * (1 - {{ var('vacancy_rate') }}) * (1 - {{ var('management_rate') }})
        - fixed_costs                                                             as noi_today,
    market_rent * 12 * (1 - {{ var('vacancy_rate') }}) * (1 - {{ var('management_rate') }})
        - fixed_costs                                                             as noi_market
from costs
