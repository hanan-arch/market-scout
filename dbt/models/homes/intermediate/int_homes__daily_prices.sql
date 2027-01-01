-- One row per building, per day. The same building is often on two or three sites:
-- the lowest asking price is the one we negotiate from.
with per_day as (
    select
        property_key,
        run_date,
        min(asking_price)                                       as asking_price,
        string_agg(distinct source, ', ' order by source)       as listed_on_sites
    from {{ ref('stg_homes__listings') }}
    group by property_key, run_date
)

select
    *,
    lag(asking_price) over (partition by property_key order by run_date) as previous_price,
    first_value(asking_price) over (partition by property_key order by run_date) as first_price,
    min(run_date) over (partition by property_key)                       as first_seen
from per_day
