-- What does this car really lease for? Built from every offer read, not only the good ones,
-- so the agent's thresholds can be checked against the market instead of a hunch.
select
    search_name,
    is_demo,
    count(*)                                              as offers,
    round(min(effective_pct), 3)                          as best_pct,
    round(quantile_cont(effective_pct, 0.25), 3)          as good_pct,
    round(median(effective_pct), 3)                       as typical_pct,
    round(median(effective_monthly))                      as typical_monthly,
    count(*) filter (where verdict != 'skip')             as alerts
from {{ ref('stg_cars__offers') }}
where not msrp_estimated      -- a guessed sticker price would bend the percentages
group by search_name, is_demo
