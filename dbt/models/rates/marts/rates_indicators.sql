-- The newest value of each market and housing number, and how it moved in a year.
with ranked as (
    select
        series,
        observed_on,
        value,
        row_number() over (partition by series order by observed_on desc) as age
    from {{ ref('stg_rates__context') }}
),

latest as (
    select * from ranked where age = 1
),

-- the last value published at least a year before the newest one
year_ago as (
    select l.series, max_by(r.value, r.observed_on) as value
    from latest as l
    inner join ranked as r
        on l.series = r.series and r.observed_on <= l.observed_on - interval 1 year
    group by l.series
)

select l.series, l.observed_on, l.value, y.value as value_year_ago
from latest as l
left join year_ago as y on l.series = y.series
