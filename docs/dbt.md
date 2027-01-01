# The dbt project

Python loads raw rows into DuckDB. dbt turns them into the tables the reports read, and tests the results.
A failed test stops the run, so a wrong number is not shown.

## Layout

One folder per domain (`homes`, `cars`, `rates`). Inside it, one folder per layer, each with its SQL models and a YAML
file that describes and tests them.

| Layer | What it does | Built as |
|---|---|---|
| `staging` | light cleaning, one model per raw input | view |
| `intermediate` | business steps (homes only) | view |
| `marts` | what the reports read | table |

`_sources.yml` names the raw tables. `_staging.yml`, `_intermediate.yml` and the marts YAML describe the models.

## Sources

Raw tables in the `raw` schema, written by Python.

| Source table | What is in it | Read by |
|---|---|---|
| `listings` | one row per listing, per site, per day | `stg_homes__listings` |
| `public_records` | New Jersey and New York City property records | `stg_homes__public_records` |
| `decisions` | what was decided, from `decisions.csv` | `stg_homes__decisions` |
| `hand_checks` | what a person looked up, from `checked.csv` | `stg_homes__hand_checks` |
| `lease_offers` | every lease offer read, skipped ones too | `stg_cars__offers` |
| `mortgage_rates` | weekly 30 and 15 year rates from FRED | `stg_rates__weekly` |
| `rate_context` | 10-year Treasury, Fed lending survey, market numbers | `stg_rates__context` |

## Seeds

CSV files kept in git, for assumptions a person sets.

| Seed | What is in it | Read by |
|---|---|---|
| `homes_markets` | per town: rents, tax rate, rent control, travel time | `int_homes__income` |
| `homes_expense_rates` | yearly cost per unit and loan terms, by building size | `int_homes__income`, `homes_statement` |

## Lineage

```mermaid
flowchart LR
  l[(listings)] --> sl[stg_homes__listings] --> dp[int_homes__daily_prices] --> cl[int_homes__current_listings]
  sl --> cl
  cl --> inc[int_homes__income] --> off[int_homes__offers] --> ret[int_homes__returns]
  off --> five[int_homes__five_years]
  pr[(public_records)] --> spr[stg_homes__public_records] --> inc
  hc[(hand_checks)] --> shc[stg_homes__hand_checks] --> inc
  ret --> checks[homes_checks]
  five --> checks
  spr --> checks
  shc --> checks
  ret --> deals[homes_deals]
  five --> deals
  checks --> deals
  dec[(decisions)] --> sdec[stg_homes__decisions] --> deals
  ret --> cases[homes_cases]
  ret --> st[homes_statement]
  dp --> pc[homes_price_changes]
  deals --> sens[homes_rate_sensitivity]
  rw --> sens
  mr[(mortgage_rates)] --> srw[stg_rates__weekly] --> rw[rates_weekly] --> pay[rates_payment_impact]
  rc[(rate_context)] --> src[stg_rates__context] --> sp[rates_spread]
  srw --> sp
  src --> lend[rates_lending]
  src --> ind[rates_indicators]
  lo[(lease_offers)] --> sco[stg_cars__offers] --> mkt[cars_market]
```

## Models

### Homes

| Model | Reads | What it answers |
|---|---|---|
| `stg_homes__listings` | `listings` | cleaned listings |
| `stg_homes__public_records` | `public_records` | what the records say per building |
| `stg_homes__decisions` | `decisions` | the latest decision per building |
| `stg_homes__hand_checks` | `hand_checks` | the latest hand check per building and check |
| `int_homes__daily_prices` | `stg_homes__listings` | one row per building per day, lower price wins |
| `int_homes__current_listings` | `daily_prices`, `stg_homes__listings` | what is on the market now |
| `int_homes__income` | `current_listings`, both seeds, hand checks, records | net income at today's and market rents |
| `int_homes__offers` | `income` | the most we can pay |
| `int_homes__returns` | `offers` | cash flow and returns at asking and at our max |
| `int_homes__five_years` | `offers` | buy, hold 5 years, sell, against an index fund |
| `homes_deals` (mart) | `returns`, `five_years`, `homes_checks`, decisions | ranked buildings with a verdict and an offer |
| `homes_checks` (mart) | `returns`, `five_years`, hand checks, records | 18 checks per building |
| `homes_cases` (mart) | `returns` | bad, normal and good year |
| `homes_statement` (mart) | `returns`, `homes_expense_rates` | every dollar in and out, line by line |
| `homes_price_changes` (mart) | `daily_prices` | every price a seller moved |
| `homes_rate_sensitivity` (mart) | `homes_deals`, `rates_weekly` | cash flow at this week's rate |

### Rates

| Model | Reads | What it answers |
|---|---|---|
| `stg_rates__weekly` | `mortgage_rates` | cleaned weekly rates |
| `stg_rates__context` | `rate_context` | cleaned Treasury, lending and market series |
| `rates_weekly` (mart) | `stg_rates__weekly` | each week with its changes and 52-week range |
| `rates_payment_impact` (mart) | `rates_weekly` | the monthly payment per loan size, now and before |
| `rates_spread` (mart) | both staging models | how much of a move is Treasury and how much is spread |
| `rates_lending` (mart) | `stg_rates__context` | are banks tightening on apartment loans |
| `rates_indicators` (mart) | `stg_rates__context` | latest market and housing numbers |

### Cars

| Model | Reads | What it answers |
|---|---|---|
| `stg_cars__offers` | `lease_offers` | cleaned offers with the all-in monthly cost |
| `cars_market` (mart) | `stg_cars__offers` | typical and best cost per car |

## Macros

| Macro | File | What it does |
|---|---|---|
| `annual_debt_constant(rate, years)` | `finance.sql` | yearly mortgage payment for each $1 borrowed |
| `loan_left(rate, after_years, years)` | `finance.sql` | share of the loan still owed after some years |
| `round_down_offer(amount)` | `finance.sql` | rounds an offer down to the next step |
| `monthly_payment(rate, years)` | `rates.sql` | monthly payment for each loan size |
| `usd(amount)` | `text.sql` | prints a number as dollars |
| `pct(share)` | `text.sql` | prints a share as a percent |
| `check(position, name, status, note, caps_verdict)` | `text.sql` | one checklist line worked out from the data |
| `hand_check(position, name, how, caps_verdict)` | `text.sql` | a line only a person can answer, "unknown" until they do |
| `answered_by(position, name, status, note, how, caps_verdict)` | `text.sql` | answered from public records, and a person's answer wins |

## The 18 checks

Buy box, First screen, Bedrooms, Legal units, Condition, Rent today, Cash flow at our max, Stress test,
Sold prices nearby, Fresh listing, Close to Manhattan, Rent control, Rent after renovation, Open violations,
Flood zone, Street View, Seller, Beats an index fund.

Some checks cap the verdict: if one fails, the building cannot be "Pursue". They are Legal units, Condition,
Cash flow at our max, Sold prices nearby, Fresh listing, Close to Manhattan, Rent control, Open violations and Street View.
Return targets and limits are `vars` in `dbt_project.yml`.

## Tests

Three kinds, all run by `dbt build`.

### Column tests (in the YAML files)

| Test | What it guards | Where |
|---|---|---|
| `unique` | no building, rank or town appears twice | `homes_deals`, `homes_rate_sensitivity`, `homes_markets` |
| `not_null` | values the report cannot do without | deals, checks, cases, statement, price changes, rates |
| `accepted_values` | only known verdicts, statuses, series and origins | `homes_deals`, `homes_checks`, `stg_cars__offers`, rate sources |
| `relationships` | every check and rate row belongs to a real deal | `homes_checks`, `homes_rate_sensitivity` |

### Singular tests (`dbt/tests/`)

Each is a query that returns the rows that break a rule, so passing means no rows.

| Test | The rule |
|---|---|
| `homes_offer_meets_return_targets` | at our max, a building without rent upside meets the cap rate and cash-on-cash targets |
| `homes_statement_adds_up` | the itemized table matches the income the offer came from |
| `homes_cash_to_buy_is_one_figure` | the table, the card and the five-year view use the same cash to buy |
| `homes_every_building_gets_every_check` | all 18 checks exist for every building |
| `homes_every_city_has_assumptions` | no town is missing from the seed and silently dropped |
| `homes_a_capped_building_is_never_pursue` | a failed capping check really does stop "Pursue" |
| `homes_a_guessed_rent_is_never_pursue` | a building with an assumed rent is never "Pursue" |
| `cars_effective_cost_is_reproducible` | SQL and Python get the same all-in monthly cost |
| `rates_one_row_per_week` | one row per series and week |

### Unit tests (made-up input, expected output)

| Test | What it proves |
|---|---|
| `three_unit_building_matches_a_hand_calculation` | the offer math, including sale-price cap and rent control |
| `same_building_on_two_sites_uses_the_lower_price` | duplicates merge correctly |
| `five_years_match_a_hand_calculation` | the five-year return |
| `a_partial_tax_bill_is_replaced` | a partial or missing tax bill is estimated |
| `payment_matches_a_bank_calculator` | the mortgage payment formula |
| `changes_look_back_by_date_not_by_row` | a missing week does not shift "a year ago" |
| `the_two_parts_of_a_move_add_up` | Treasury part plus spread part equals the rate move |

## Run it

Run the whole project on made-up data, dbt tests included:

```bash
make test
```

Browse the models and their lineage in dbt's own documentation site:

```bash
make docs
```
