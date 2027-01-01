-- One row per series and week, with the context a reader needs: is this high, and is it moving?
-- Everything looks back by date, not by counting rows. If FRED skips a week, "a year ago" is still
-- a year ago, and a change is empty when the week it compares with is missing.
with weekly as (
    select * from {{ ref('stg_rates__weekly') }}
),

-- Where does each week sit against the years before it?
in_range as (
    select
        this_week.series,
        this_week.week_ending,
        min(earlier.week_ending) as range_from,
        min(earlier.rate_pct) as low_range,
        max(earlier.rate_pct) as high_range,
        round(100.0 * sum(case when earlier.rate_pct < this_week.rate_pct then 1 else 0 end) / count(*)) as pct_weeks_lower
    from weekly as this_week
    inner join weekly as earlier
        on this_week.series = earlier.series
        and earlier.survey_week between this_week.survey_week - 7 * (52 * {{ var('range_years', 5) }} - 1)
        and this_week.survey_week
    group by this_week.series, this_week.week_ending
)

select
    this_week.series,
    this_week.week_ending,
    this_week.rate_pct,
    this_week.loaded_from,
    round(this_week.rate_pct - week_ago.rate_pct, 2) as change_1w,
    round(this_week.rate_pct - month_ago.rate_pct, 2) as change_4w,
    round(this_week.rate_pct - quarter_ago.rate_pct, 2) as change_13w,
    round(this_week.rate_pct - year_ago.rate_pct, 2) as change_1y,
    round(avg(this_week.rate_pct) over (by_week range between interval 3 weeks preceding and current row), 3) as avg_4w,
    min(this_week.rate_pct) over (by_week range between interval 51 weeks preceding and current row) as low_52w,
    max(this_week.rate_pct) over (by_week range between interval 51 weeks preceding and current row) as high_52w,
    in_range.range_from,
    in_range.low_range,
    in_range.high_range,
    in_range.pct_weeks_lower,
    this_week.week_ending = max(this_week.week_ending) over (partition by this_week.series) as is_latest
from weekly as this_week
inner join in_range
    on this_week.series = in_range.series and this_week.week_ending = in_range.week_ending
left join weekly as week_ago
    on this_week.series = week_ago.series and week_ago.survey_week = this_week.survey_week - 7
left join weekly as month_ago
    on this_week.series = month_ago.series and month_ago.survey_week = this_week.survey_week - 28
left join weekly as quarter_ago
    on this_week.series = quarter_ago.series and quarter_ago.survey_week = this_week.survey_week - 91    -- 13 weeks
left join weekly as year_ago
    on this_week.series = year_ago.series and year_ago.survey_week = this_week.survey_week - 364    -- 52 weeks
window by_week as (partition by this_week.series order by this_week.survey_week)
