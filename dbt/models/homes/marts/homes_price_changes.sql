-- Every time a seller moved the price.
select
    property_key,
    run_date       as changed_on,
    previous_price,
    asking_price   as new_price,
    asking_price - previous_price                                   as change,
    round(asking_price / previous_price::double - 1, 4)             as change_pct
from {{ ref('int_homes__daily_prices') }}
where asking_price != previous_price
