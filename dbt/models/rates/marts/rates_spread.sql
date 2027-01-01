-- The 30-year rate split in two: the 10-year Treasury yield, and the spread lenders charge on top of it.
-- Freddie Mac's survey covers Thursday to Wednesday and comes out on Thursday, so the Treasury yield is the
-- average of those same days. The two parts of a change always add up to the change in the rate.
with mortgage as (
    select * from {{ ref('stg_rates__weekly') }} where series = 'MORTGAGE30US'
),

weekly as (
    select
        mortgage.week_ending,
        mortgage.survey_week,
        mortgage.rate_pct,
        round(avg(treasury.value), 2) as treasury_pct,
        round(mortgage.rate_pct - round(avg(treasury.value), 2), 2) as spread
    from mortgage
    inner join {{ ref('stg_rates__context') }} as treasury
        on treasury.series = 'DGS10'
        and treasury.observed_on between mortgage.week_ending - 7 and mortgage.week_ending - 1
    group by mortgage.week_ending, mortgage.survey_week, mortgage.rate_pct
),

in_range as (
    select
        this_week.week_ending,
        min(earlier.week_ending) as range_from,
        round(avg(earlier.spread), 2) as spread_avg,
        min(earlier.spread) as spread_low,
        max(earlier.spread) as spread_high
    from weekly as this_week
    inner join weekly as earlier
        on earlier.survey_week between this_week.survey_week - 7 * (52 * {{ var('range_years', 5) }} - 1)
        and this_week.survey_week
    group by this_week.week_ending
),

periods as (
    select * from (values (1), (4), (13), (52)) as t (weeks)
)

-- One row per week and period. An empty change means the week to compare with is missing.
select
    this_week.week_ending,
    periods.weeks,
    this_week.rate_pct,
    this_week.treasury_pct,
    this_week.spread,
    round(this_week.rate_pct - before.rate_pct, 2) as rate_change,
    round(this_week.treasury_pct - before.treasury_pct, 2) as treasury_change,
    round(this_week.spread - before.spread, 2) as spread_change,
    in_range.range_from,
    in_range.spread_avg,
    in_range.spread_low,
    in_range.spread_high,
    this_week.week_ending = (select max(week_ending) from mortgage) as is_latest
from weekly as this_week
cross join periods
inner join in_range on this_week.week_ending = in_range.week_ending
left join weekly as before
    on before.survey_week = this_week.survey_week - 7 * periods.weeks
