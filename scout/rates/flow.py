"""Mortgage rates ETL: extract -> load -> model -> report."""
from datetime import UTC, datetime
from pathlib import Path

import requests

from scout.core import flow, settings, warehouse
from scout.core.http import PoliteClient, SourceRefused
from scout.rates import fred, loan, report

SAMPLE_DIR = warehouse.ROOT / "sample_data" / "rates"
RAW_SCHEMA = {"series": "varchar", "week_ending": "date", "rate_pct": "double", "loaded_from": "varchar"}
CONTEXT_SCHEMA = {"series": "varchar", "observed_on": "date", "value": "double", "loaded_from": "varchar"}


def loaded():
    with warehouse.connect() as con:
        return bool(con.execute("select count(*) from information_schema.tables "
                                "where table_name = 'mortgage_rates'").fetchone()[0])


def is_number(value, kinds=(int, float)):
    return isinstance(value, kinds) and not isinstance(value, bool)     # in Python, True is also an int


def read_settings(path):
    values = settings.read(path)
    loans, weeks = values.get("loan_amounts"), values.get("history_weeks")
    if not isinstance(loans, list) or not loans or not all(is_number(x) and 0 < x < 1e9 for x in loans):
        raise settings.SetupError(f"{path}: loan_amounts must be a list of dollar amounts above 0, "
                                  f"like [300000, 500000]. Got {loans!r}")
    if not is_number(weeks, int) or not 2 <= weeks <= 5200:
        raise settings.SetupError(f"{path}: history_weeks must be a whole number from 2 to 5200. Got {weeks!r}")
    years = values.setdefault("range_years", 5)
    if not is_number(years, int) or not 1 <= years <= 30:
        raise settings.SetupError(f"{path}: range_years must be a whole number from 1 to 30. Got {years!r}")
    return values


def fetch(ctx, series):
    if ctx["sample"]:
        text, origin = (SAMPLE_DIR / f"{series}.csv").read_text(encoding="utf-8"), "sample"
    else:
        text, origin = ctx["client"].text(fred.URL.format(series=series)), "fred"
    return [{**row, "loaded_from": origin} for row in fred.parse(text, series)]


def extract(ctx):
    """The 30-year rate must arrive. Any other series that fails is left out and named in the report."""
    ctx["rows"], ctx["context"], ctx["failed"] = fetch(ctx, fred.HEADLINE), [], {}
    for series in [*fred.SERIES, *fred.CONTEXT]:
        if series == fred.HEADLINE:
            continue
        try:
            rows = fetch(ctx, series)
        except (SourceRefused, requests.RequestException, ValueError, OSError) as error:
            ctx["failed"][series] = type(error).__name__
            continue
        if series in fred.SERIES:
            ctx["rows"] += rows
        else:
            ctx["context"] += [{"series": series, "observed_on": row["week_ending"], "value": row["rate_pct"],
                                "loaded_from": row["loaded_from"]} for row in rows]
    missing = f", could not read {', '.join(ctx['failed'])}" if ctx["failed"] else ""
    return f"{len(ctx['rows'])} weekly rates, {len(ctx['context'])} context values{missing}"


def load(ctx):
    """Upsert by series and week, so late revisions overwrite and re-runs add nothing.

    A series that failed this run is removed, so old numbers are never shown as this week's.
    """
    origin = ctx["rows"][0]["loaded_from"]
    with warehouse.connect() as con:
        count = warehouse.replace_rows(con, "raw.mortgage_rates", RAW_SCHEMA, ctx["rows"],
                                       keys=["series", "week_ending"])
        # Never mix made-up rates with real ones, in either direction. Runs last, so a failed load deletes nothing.
        con.execute("delete from raw.mortgage_rates where loaded_from <> ?", [origin])
        # FRED sends the whole series each time, so each context series is replaced as one piece.
        count += warehouse.replace_rows(con, "raw.rate_context", CONTEXT_SCHEMA, ctx.get("context", []),
                                        keys=["series"])
        con.execute("delete from raw.rate_context where loaded_from <> ?", [origin])
        for series in ctx.get("failed", {}):
            table = "raw.mortgage_rates" if series in fred.SERIES else "raw.rate_context"
            con.execute(f"delete from {table} where series = ?", [series])
    return f"{count} rows"


def model(ctx):
    return flow.dbt_build("path:models/rates", {"loan_amounts": ctx["settings"]["loan_amounts"],
                                                "range_years": ctx["settings"]["range_years"]})


def run(output_dir, config_path=settings.CONFIGS / "rates" / "rates.yml", sample=False, client=None, now=None):
    """now is only for tests and replays: the time to judge whether the feed is stale."""
    values = read_settings(config_path)
    # With your own loan saved, every payment on the page is for your amount and not the example ones.
    amount = None if sample else loan.read().get("amount")
    if amount:
        values["loan_amounts"] = [amount]
    ctx = {"settings": values, "output": Path(output_dir), "sample": sample,
           "client": client or PoliteClient(), "now": now or datetime.now(UTC)}
    steps = [("extract", extract), ("load", load), ("model", model), ("report", report.write)]
    return flow.run_steps("rates", steps, ctx)
