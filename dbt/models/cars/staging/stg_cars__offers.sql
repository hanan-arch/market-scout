select
    search_name,
    post_id,
    title,
    link,
    posted_at,
    msrp,
    monthly,
    term_months,
    due_at_signing,
    broker_fee,
    miles_per_year,
    region,
    is_demo,
    tax_included,
    model,
    coalesce(msrp_estimated, false) as msrp_estimated,
    effective_monthly,
    effective_pct,
    verdict,
    reason
from {{ source('raw_cars', 'lease_offers') }}
where msrp > 0
