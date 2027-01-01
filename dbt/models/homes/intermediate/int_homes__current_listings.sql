-- Buildings still on the market on the latest day, with the best facts from any site.
with latest as (
    select max(run_date) as run_date from {{ ref('stg_homes__listings') }}
),

facts as (
    select
        l.property_key,
        min(l.address)                  as address,
        min(l.city)                     as city,
        max(l.units)                    as units,
        max(l.beds)                     as beds,
        max(l.annual_tax)               as annual_tax,
        max(l.posted_rent)              as posted_rent,
        bool_or(l.landlord_pays_heat)   as landlord_pays_heat,
        min(l.listed_on)                as listed_on,
        max(l.link)                     as link,
        max(l.year_built)               as year_built,
        max(l.listing_market_rent)      as listing_market_rent,
        max(l.sold_price_nearby)        as sold_price_nearby,
        max(l.listing_renovation_per_unit) as listing_renovation_per_unit,
        max(l.latitude)                 as latitude,
        max(l.longitude)                as longitude
    from {{ ref('stg_homes__listings') }} as l
    inner join latest using (run_date)
    group by l.property_key
)

select
    facts.*,
    prices.run_date,
    prices.asking_price,
    prices.previous_price,
    prices.first_seen,
    prices.listed_on_sites,
    -- on the very first run everything is new to us, so nothing is flagged
    prices.first_seen = prices.run_date
        and prices.first_seen > (select min(run_date) from {{ ref('stg_homes__listings') }}) as is_new,
    greatest(0, 1 - prices.asking_price / prices.first_price::double)  as price_cut_pct
from facts
inner join {{ ref('int_homes__daily_prices') }} as prices using (property_key)
inner join latest using (run_date)
