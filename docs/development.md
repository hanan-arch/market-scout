# Working on it

## Set up

Python 3.11 to 3.14, on macOS or Linux.

```bash
make setup                 # virtual environment and packages
source .venv/bin/activate
make demo                  # all three on invented data, reports in output/
```

## Check a change

```bash
make lint                  # ruff
make test                  # Python tests, which also run dbt
```

CI runs the same two commands.

To run one dbt model or its tests by hand, after `make demo`:

```bash
SCOUT_DB="$PWD/output/demo.duckdb" dbt build --project-dir dbt --profiles-dir dbt --select homes_deals
```

## Make a common change

| To | Change |
|---|---|
| Search another town | add a row to `dbt/seeds/homes_markets.csv`, then the town to `cities` in `configs/homes/buy_box.yml` |
| Hunt another car | copy a file in `configs/cars/`, or use "Add a car" on the settings page |
| Change a return target | `configs/homes/buy_box.yml`, or the settings page |
| Read another listing file format | add a `parse` function in `scout/homes/sources/`, register it in `__init__.py` with its file name |
| Add a mortgage series | add it to `SERIES` or `CONTEXT` in `scout/rates/fred.py`, and to the accepted values in `dbt/models/rates/staging/_sources.yml` |
| Add a message channel | add a function to `CHANNELS` in `scout/core/notify.py` |
| Rebuild the sample data | `python scripts/make_sample_data.py` |

## House rules

- Python collects. SQL holds the business rules for buildings and rates. Lease scoring is Python.
- A new source is reported as a gap when it fails. It never disappears quietly.
- A test for a new post format comes before the parser change.
- Real data never goes in the repo. Sample data is invented.
- A test never calls a real service.

## The demo site

Built from the sample data only, and published by `.github/workflows/pages.yml`:

```bash
python scripts/build_demo.py    # writes site/
```
