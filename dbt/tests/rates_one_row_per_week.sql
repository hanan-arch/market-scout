select series, week_ending, count(*) as rows_found
from {{ ref('rates_weekly') }}
group by series, week_ending
having count(*) > 1
