# Mortgage rates ETL

Weekly 30-year and 15-year rates (Freddie Mac's survey, from FRED), turned into monthly payments.

- **Extract:** public CSV from FRED by default, no key. `--sample` uses invented rates, for working offline. A missing
  week (`.`) is skipped. A value that cannot be a mortgage rate stops the run.
- **Load:** upsert by series and week. Late revisions overwrite, re-runs add nothing. Real and sample rates are never
  mixed: loading one removes the other.
- **Model:** `rates_weekly` adds the weekly and yearly change, a 4-week average and the 52-week range. They look back by
  date, so a missing week does not shift them. `rates_payment_impact` turns the rate into dollars.
- **Report:** what changed, rates, chart, payments and five checks on one page: is the newest week in, are both rates from
  the same week, is a week missing, is this week's move unusually large, were all sources read. If the newest week is more than 9 days old, the report says so
  and the run logs a warning. `--notify slack` or `--notify email` sends the same numbers as a message.
- **Downstream:** `homes_rate_sensitivity` shows each building's cash flow at the current rate.

```bash
python -m scout rates             # real rates
python -m scout rates --sample    # invented rates
```

Settings are in `configs/rates/rates.yml`: the loan sizes in the payment table, and how many weeks the chart shows.
A bad value stops the run with a message that says what to fix.

## What the report shows

It leads with what changed and what it means, and does not forecast:

- The 30-year rate over 1, 4, 13 and 52 weeks, the monthly payment on the first loan size in the config, and where today
  sits in the last `range_years` years.
- How much of the 13-week move came from the 10-year Treasury yield and how much from the spread over it.
- 15 against 30 years (payment and total interest), and what a quarter point adds.
- The Federal Reserve's quarterly survey on whether banks are tightening apartment building loans.

| FRED series | What | How often |
|---|---|---|
| MORTGAGE30US, MORTGAGE15US | Freddie Mac survey | weekly |
| DGS10 | 10-year Treasury yield | daily |
| SUBLPDRCSM | Net share of banks tightening apartment (5+ unit) loan standards | quarterly |

The spread is the 30-year rate minus the average 10-year yield over the Thursday to Wednesday the survey covers, so a move
in the rate is always the Treasury move plus the spread move. Only the 30-year series can stop a run. Any other that fails
is left out, named at the top of the report, and its stored rows are removed so old numbers never pass as new.

## The chart

Move over it, touch it or use the arrow keys to read the date and rate of any week. The survey is weekly, so there are no
daily points.

To mark the day you took a loan, set `SCOUT_LOAN_DATE` in `.env`. The chart shows it and compares that week's rate with
today's, in points and dollars a month. The date stays on your computer: sample runs and messages never show it.

## Markets, and your own loan

Under the chart: the S&P 500, home prices (US and New York area), median sale price, new homes for sale and started, and
rental vacancy, all from FRED. Save your loan on the "Your loan" page and the report shows your payment, what you still
owe and what refinancing today would change. It is kept in `inbox/loan.yml`, which git ignores.

## Using the real data

The mortgage series belong to Freddie Mac. FRED's [terms](https://fred.stlouisfed.org/legal/) allow displaying them with credit,
which the report gives, but restrict storing copies, including in your own database. So this repo has no real values and
no screenshots of them, and the weekly GitHub job only checks that the live source still works, without publishing the
report. A live run does keep the rates in a DuckDB file on your machine, so read the terms before you rely on it.

The picture below uses invented rates.

![Rates report](rates.png)
