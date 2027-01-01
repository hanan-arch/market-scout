# Architecture

market-scout is one Python package and one dbt project over a DuckDB file. There is no server, queue or scheduler of its
own: each project is one command that runs its steps in order and stops.

## The shape every project shares

1. **Collect** in Python, and refuse input that does not make sense.
2. **Load** into `raw` tables in DuckDB. Loading the same data twice changes nothing.
3. **Model** with `dbt build`, which also runs the tests. A failed test stops the run.
4. **Report** as one HTML page.
5. **Send** it, only if you add `--notify`.

The step runner is a short file, [`scout/core/flow.py`](../scout/core/flow.py). Steps are plain functions, logged with
their time. Each could be wrapped as a task in Airflow or Dagster.

## Real estate

```mermaid
flowchart TB
  r["rates<br/>load FRED if the stored week is old"] --> c
  api["RentCast API"] --> c["collect<br/>one Listing shape, buy box, known towns"]
  files["saved site files<br/>listings.csv"] --> c
  c --> h["by hand<br/>checked.csv, findings.csv, decisions.csv"]
  h --> l["load<br/>one row per listing, site and day"]
  l --> m["dbt build<br/>staging, intermediate, marts"]
  m --> p["public records<br/>NJ and NYC, best 40"]
  p -- "something new: build again" --> m
  p --> rep["report"]
```

A run reads either the RentCast API or a folder of files, never both. Sample runs look up no public records.

## Car leases

```mermaid
flowchart TB
  rss["RSS feed"] --> r["read"]
  json["lease_feed.json<br/>from your own collector"] --> r
  r --> cov["coverage<br/>which hours did we miss?"]
  cov --> s["score<br/>extract the numbers, run the checks"]
  s --> mem["remember<br/>raw.lease_offers"]
  mem --> m["dbt build<br/>market numbers"]
  m --> f["facts<br/>recalls, fuel economy, loan rate"]
  f --> rep["report"] --> send["send"] --> done["mark as shown,<br/>save how far we read"]
```

Scoring happens in Python, because a deal is judged the moment it is read. A dbt test works out the monthly cost again in
SQL, and the two have to agree. A deal is marked as shown only after the send step, so a failed run shows it again.

## Mortgage rates

```mermaid
flowchart LR
  fred["FRED CSV<br/>4 series"] --> e["extract<br/>check every value"]
  e --> l["load<br/>upsert by series and week"]
  l --> m["dbt build<br/>changes, payments, spread"]
  m --> rep["report"]
```

Only the 30-year rate is required. Any other series that fails is named in the report, and its old rows are removed.

## Data layers

| Layer | Made by | Holds | Built as |
|---|---|---|---|
| `raw` | Python | what came in, typed, with almost no logic (cars also stores its score) | tables |
| staging | dbt | light cleaning, one model per raw input | views |
| intermediate | dbt | business steps: prices per day, income, offers, returns | views |
| marts | dbt | what the reports read | tables |

Only real estate needs an intermediate layer. Cars and rates go from staging to marts.

| Project | Raw tables | Marts | What one row is |
|---|---|---|---|
| homes | `listings`, `hand_checks`, `decisions`, `public_records` | `homes_deals`, `homes_checks`, `homes_cases`, `homes_price_changes`, `homes_rate_sensitivity` | building; building and check; building, price and case; price move; building |
| cars | `lease_offers`, `feed_reads` | `cars_market` | search, split into new and demo |
| rates | `mortgage_rates`, `rate_context` | `rates_weekly`, `rates_payment_impact`, `rates_spread`, `rates_lending` | series and week; series and loan size; period compared; survey quarter |

The steps inside the real estate models are listed in [homes.md](homes.md#flow).

Numbers that are opinions or assumptions are not buried in SQL. Town rents and rent rules are in
`dbt/seeds/homes_markets.csv`, expense rates in `dbt/seeds/homes_expense_rates.csv`, return targets in
`configs/homes/buy_box.yml` and the `vars` of `dbt/dbt_project.yml`.

`make docs` opens dbt's own documentation and lineage graph. Run `make demo` first.

## Private collectors, public product

Some sites can be read by a person but not by a program. This repo does not fetch them. If you have your own way to
collect, keep it outside the repo and have it write files into `inbox/`, which git ignores:

```mermaid
flowchart LR
  subgraph private["Private, not in this repo"]
    col["your collector<br/>or your own notes"]
  end
  subgraph inbox["inbox/ (git ignored)"]
    a["homes/DATE/listings.csv"]
    b["homes/findings.csv"]
    d["homes/checked.csv<br/>homes/decisions.csv"]
    e["cars/lease_feed.json"]
  end
  col --> a
  col --> b
  col --> d
  col --> e
  a --> s["python -m scout"]
  b --> s
  d --> s
  e --> s
```

The file format is the whole contract: [listings and answers](homes.md#your-own-list), and the
[lease feed](cars.md#private-feed-file). A person's answer in `checked.csv` wins over a program's in `findings.csv`.
Run homes with `--input inbox/homes`.

## When something goes wrong

A missing source should never look like "nothing new".

| What happens | What the run does |
|---|---|
| One listing file cannot be read, or a site that had files on other days has none today | carries on, names the gap in the report |
| A town has no rent assumptions | leaves those listings out, names the town |
| No listing fits at all | stops with a message |
| RentCast refuses, or the request cap is reached | stops asking, reports what it has |
| A public record lookup fails | reports the count, tries again next run |
| The newest posts do not reach back to the last finished run | reports the hours it missed |
| A post whose numbers are unclear | lists it for a person, with no number |
| FRED cannot be read | homes keeps the stored rate and says so. The rates run itself stops if the 30-year series fails |
| A dbt test fails | the run stops before the report |
| A key or setting is missing | a plain message that says what to add |

## Safety

- **Web requests** for pages and feeds go through one [client](../scout/core/http.py) that obeys `robots.txt`, names
  itself, waits between calls and treats 401, 403 and 429 as a final answer. Documented APIs (RentCast, and the car facts)
  are called directly.
- **Keys** come from `.env` or the environment, never from a settings file. The settings page only says whether one is set.
- **The settings page** has no login. It listens on `127.0.0.1` only and refuses form posts from another site.
- **Sample data** goes to its own database file, so invented rows never mix with real ones.
- **Data that is not yours to share** stays on your computer: `inbox/`, `output/`, `.cache/` and `*.duckdb` are all
  git ignored.

## Testing

| Kind | Where | What it protects |
|---|---|---|
| Python tests | `tests/` | parsing, scoring, request limits, web page, whole runs |
| dbt data and unit tests | `dbt/models/**/*.yml` | the offer math, accepted values, required columns |
| dbt rule tests | `dbt/tests/` | promises: every building gets all 18 checks, no offer breaks the return targets |

Tests make no calls to real services. They use stand-ins and invented data.

On GitHub, `ci.yml` runs lint and tests on every pull request and on every push to `main`. `weekly_rates.yml` checks once
a week that the live FRED source still works.

## Limits

- Built for one person on one computer. DuckDB allows one writer at a time, so do not run two projects at the same moment.
- Each run rebuilds the dbt models in full. That is right at this size, a few thousand rows.
- No history of the marts is kept. The raw listings per day and the rates per week are.
- The RentCast source is tested against a stand-in, not yet against the live API. The same is true of `--use-claude` and
  of the fuel economy service.
- Each project page lists its own limits: [homes](homes.md#known-limits), [cars](cars.md#known-limits).
