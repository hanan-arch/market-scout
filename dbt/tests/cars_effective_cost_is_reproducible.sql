-- Recompute the Python score in SQL. Two implementations have to agree.
select post_id, effective_monthly
from {{ ref('stg_cars__offers') }}
where abs(effective_monthly - (monthly * term_months + due_at_signing + broker_fee) / term_months) > 0.01
