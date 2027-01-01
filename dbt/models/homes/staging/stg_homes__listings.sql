-- One row per listing, per site, per day. Light cleaning only.
select
    run_date,
    source,
    source_id,
    property_key,
    trim(address)                                as address,
    trim(city)                                   as city,
    units,
    beds,
    price                                        as asking_price,
    annual_tax,
    nullif(posted_rent, 0)                       as posted_rent,
    coalesce(landlord_heat, true)                as landlord_pays_heat,
    listed_on,
    link,
    year_built,
    market_rent                                  as listing_market_rent,
    sold_price_nearby,
    renovation_per_unit                          as listing_renovation_per_unit,
    latitude,
    longitude
from {{ source('raw', 'listings') }}
where price > 0
qualify row_number() over (
    partition by run_date, source, source_id order by price
) = 1
