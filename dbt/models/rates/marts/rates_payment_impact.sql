-- The same rate, in dollars: what each loan size costs per month now and before, and in interest over the whole loan.
{% set term = "(case latest.series when 'MORTGAGE15US' then 15 else 30 end)" %}
with loans as (
    select unnest({{ var('loan_amounts') }}) as loan_amount
),

latest as (
    select * from {{ ref('rates_weekly') }} where is_latest
)

select
    latest.series,
    latest.week_ending,
    loans.loan_amount,
    latest.rate_pct,
    {{ term }} as term_years,
    {{ monthly_payment('latest.rate_pct', term) }} as monthly_payment,
    {{ monthly_payment('latest.rate_pct - latest.change_1w', term) }} as monthly_payment_week_ago,
    {{ monthly_payment('latest.rate_pct - latest.change_4w', term) }} as monthly_payment_4w_ago,
    {{ monthly_payment('latest.rate_pct - latest.change_13w', term) }} as monthly_payment_13w_ago,
    {{ monthly_payment('latest.rate_pct - latest.change_1y', term) }} as monthly_payment_year_ago,
    {{ monthly_payment('latest.rate_pct + 0.25', term) }} - {{ monthly_payment('latest.rate_pct', term) }} as quarter_point_costs,
    -- every payment made, minus the money borrowed
    round(loans.loan_amount * {{ annual_debt_constant('(latest.rate_pct / 100)', term) }} * {{ term }} - loans.loan_amount)
        as total_interest
from latest
cross join loans
