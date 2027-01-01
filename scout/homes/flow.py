"""Real estate deal desk: rates -> collect -> read hand checks -> load -> model -> report."""
import csv
import logging
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import requests

from scout.core import flow, settings, warehouse
from scout.core.http import PoliteClient, SourceRefused
from scout.core.settings import ROOT, SetupError
from scout.homes import decisions, own_rents, records, report
from scout.homes.listing import property_key
from scout.homes.sources import FILE_PATTERN, SOURCES, rentcast
from scout.rates import flow as rates

log = logging.getLogger("scout")

SAMPLE_DIR = ROOT / "sample_data" / "homes"
MARKETS = ROOT / "dbt" / "seeds" / "homes_markets.csv"
MAX_RATE_AGE_DAYS = 9       # FRED is weekly: older than this means a newer week should be out
RECORD_DAYS = 30            # ask the public records again after this long
MAX_LOOKUPS = 40            # per run
RAW_SCHEMA = {
    "run_date": "date", "source": "varchar", "source_id": "varchar", "property_key": "varchar",
    "address": "varchar", "city": "varchar", "units": "integer", "beds": "integer",
    "price": "integer", "annual_tax": "double", "posted_rent": "double",
    "landlord_heat": "boolean", "listed_on": "date", "link": "varchar",
    "year_built": "integer", "market_rent": "double", "sold_price_nearby": "double",
    "renovation_per_unit": "double", "latitude": "double", "longitude": "double",
}

# What no free source can answer. A person looks, and writes the answer in checked.csv.
HAND_CHECKED = ROOT / "inbox" / "homes" / "checked.csv"
HAND_CHECKS = ("Legal units", "Condition", "Sold prices nearby", "Open violations", "Flood zone", "Street View")
HAND_SCHEMA = {"line": "integer", "property_key": "varchar", "check_name": "varchar", "status": "varchar",
               "note": "varchar"}


def in_buy_box(listing, box, far=False):
    """A town far from Midtown can ask for more units and a higher price."""
    min_units, min_price = box["min_units"], box["min_price"]
    if far:
        min_units, min_price = box.get("min_units_far", min_units), box.get("min_price_far", min_price)
    return min_units <= listing.units <= box["max_units"] and min_price <= listing.price <= box["max_price"]


def far_towns(max_minutes):
    with open(MARKETS, encoding="utf-8", newline="") as file:
        return {row["city"] for row in csv.DictReader(file) if int(row["minutes_to_midtown"]) > max_minutes}


def known_towns():
    """The towns we have rent assumptions for: {"Newark": "NJ"}."""
    with open(MARKETS, encoding="utf-8", newline="") as file:
        return {row["city"]: row["state"] for row in csv.DictReader(file)}


def states_for(cities):
    """["Newark"] -> {"Newark": "NJ"}. A town without rent assumptions cannot be priced, so say so first."""
    known = known_towns()
    unknown = [city for city in cities if city not in known]
    if unknown or not cities:
        problem = f"No rent assumptions for: {', '.join(unknown)}" if unknown else "No cities to search"
        raise SetupError(f"{problem}. Known towns: {', '.join(known)}. "
                         "To add one, add a row to dbt/seeds/homes_markets.csv.")
    return {city: known[city] for city in cities}


def latest_real_rate():
    """The newest week that came from FRED, or None. Sample rates do not count."""
    if not rates.loaded():
        return None
    with warehouse.connect() as con:
        return con.execute("""select max(week_ending) from raw.mortgage_rates
            where loaded_from <> 'sample'""").fetchone()[0]


def refresh_rates(ctx):
    """The deals use this week's mortgage rate. Real listings never use sample rates."""
    if ctx["sample"]:
        if not rates.loaded():
            rates.run(ctx["output"], sample=True)
        return "sample"
    latest = latest_real_rate()
    if latest and (ctx["now"]().date() - latest).days <= MAX_RATE_AGE_DAYS:
        return f"already have {latest}"
    try:
        rates.run(ctx["output"], client=ctx["rates_client"])
    except (SourceRefused, requests.RequestException, ValueError) as error:
        if not latest:
            raise SetupError(f"No mortgage rates stored yet, and FRED could not be read: {error}") from error
        ctx["gaps"].append(f"mortgage rate is from {latest}, FRED could not be read ({type(error).__name__})")
        return f"kept {latest}"
    return f"loaded {latest_real_rate()}"


def collect_files(ctx):
    """Call every source function for every day folder. One broken site never stops the rest."""
    ctx["rows"], read, gaps = [], 0, []
    days = sorted(p for p in ctx["input"].iterdir() if p.is_dir())
    # A source you never use is not a gap. One that has a file on other days and none today is.
    used = {name for name in SOURCES for day in days if (day / FILE_PATTERN[name]).exists()}
    for day in days:
        date.fromisoformat(day.name)
        for name, parse in SOURCES.items():
            path = day / FILE_PATTERN[name]
            if name not in used:
                continue
            try:
                listings = parse(path.read_text(encoding="utf-8"))
            except Exception as error:   # noqa: BLE001  a changed page layout must not hide the other sites
                gaps.append(f"{day.name} {name}: {type(error).__name__}")
                continue
            read += len(listings)
            far = ctx.get("far", ())
            ctx["rows"] += [x.to_row(day.name) for x in listings if in_buy_box(x, ctx["box"], x.city in far)]
    return finish_collect(ctx, read, gaps)


def collect_rentcast(ctx):
    """Search the cities, then read unit counts for the best few. See sources/rentcast.py for the limits."""
    client = ctx["rentcast"]
    listings, gaps = rentcast.collect(client, ctx["cities"], ctx["box"], ctx["max_lookups"])
    today = ctx["now"]().date().isoformat()
    ctx["rows"] = [x.to_row(today) for x in listings if in_buy_box(x, ctx["box"], x.city in ctx.get("far", ()))]
    return finish_collect(ctx, len(listings), gaps) + f", {client.sent} requests"


def finish_collect(ctx, read, gaps):
    for gap in gaps:
        log.warning("homes | gap: %s", gap)
    ctx["gaps"] += gaps
    unknown = Counter(row["city"] for row in ctx["rows"] if row["city"] not in known_towns())
    if unknown:
        gaps.append("no rent assumptions, so left out: "
                    + ", ".join(f"{city} ({count})" for city, count in unknown.most_common()))
        log.warning("homes | gap: %s", gaps[-1])
        ctx["gaps"].append(gaps[-1])
    ctx["rows"] = [row for row in ctx["rows"] if row["city"] not in unknown]
    if not ctx["rows"]:
        raise SetupError("No listings in the buy box. " + "; ".join(gaps))
    return f"{read} read, {len(ctx['rows'])} in the buy box, {len(gaps)} gaps"


def read_hand_checks(path):
    """address,city,check,status,note -> rows. A typo stops the run: a check must not get lost quietly."""
    if not path.exists():
        return []
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as file:
        for line, row in enumerate(csv.DictReader(file), start=2):
            row = {name: (value or "").strip() for name, value in row.items() if name}
            if row.get("check") not in HAND_CHECKS or row.get("status") not in ("pass", "warn", "fail"):
                raise SetupError(f"{path.name} line {line}: check has to be one of {', '.join(HAND_CHECKS)}, "
                                 "and status one of pass, warn, fail.")
            rows.append({"line": line, "property_key": property_key(row["address"], row["city"]),
                         "check_name": row["check"], "status": row["status"],
                         "note": row.get("note") or "Checked by hand"})
    return rows


def hand_checks(ctx):
    """The files are the whole truth, so the tables are rebuilt every run.

    findings.csv is written by a program and checked.csv by a person. The person wins.
    """
    # your own rent figure beats the listing's
    rents = own_rents.read(ctx["hand_checked"].with_name("rents.csv"))
    for row in ctx.get("rows", []):
        if row["property_key"] in rents:
            row["posted_rent"] = rents[row["property_key"]][2]
    found = read_hand_checks(ctx["hand_checked"].with_name("findings.csv"))
    rows = [{**row, "line": line} for line, row in enumerate(found + read_hand_checks(ctx["hand_checked"]))]
    decided = decisions.for_warehouse(ctx["hand_checked"].with_name("decisions.csv"))
    with warehouse.connect() as con:
        con.execute("drop table if exists raw.hand_checks")
        con.execute("drop table if exists raw.decisions")
        warehouse.replace_rows(con, "raw.hand_checks", HAND_SCHEMA, rows, keys=["line"])
        warehouse.replace_rows(con, "raw.decisions", decisions.SCHEMA, decided, keys=["line"])
    return f"{len(rows)} answers, {len(decided)} decisions"


def public_records_table(ctx):
    """The models read this table, so it has to exist even when nothing was looked up."""
    with warehouse.connect() as con:
        warehouse.replace_rows(con, "raw.public_records", records.SCHEMA, [], keys=["property_key"])


def lookups_due(today):
    """The best deals that have an office to ask, and were not asked in the last month."""
    with warehouse.connect() as con:
        return warehouse.fetch_dicts(con, """
            select d.property_key, d.address, m.records as office, l.latitude, l.longitude
            from homes_deals as d
            inner join int_homes__current_listings as l using (property_key)
            inner join homes_markets as m on m.city = d.city
            where d.verdict <> 'Pass' and m.records is not null and l.latitude is not null and l.longitude is not null
              and d.property_key not in (select property_key from raw.public_records where checked_on > ?)
            order by d.deal_rank limit ?""", [today - timedelta(days=RECORD_DAYS), MAX_LOOKUPS])


def public_records(ctx):
    """Look up the best deals in the public records, then price them again with what we learned.

    Real runs only. A lookup that fails is a gap, and is tried again next run. One that finds
    nothing is remembered too, so the same address is not asked every day.
    """
    if ctx["sample"]:
        return "sample: none"
    today = ctx["now"]().date()
    rows, failed = [], 0
    for due in lookups_due(today):
        try:
            found = records.OFFICES[due["office"]](ctx["records_client"], due["address"], due["latitude"],
                                                   due["longitude"])
        except (SourceRefused, requests.RequestException, ValueError, KeyError, TypeError) as error:
            log.warning("homes | record lookup failed (%s)", type(error).__name__)
            failed += 1
            continue
        rows.append({"property_key": due["property_key"], "checked_on": today, **(found or {})})
    if failed:
        ctx["gaps"].append(f"public records not read for {failed} building(s), they are tried again next run")
    if rows:
        with warehouse.connect() as con:
            warehouse.replace_rows(con, "raw.public_records", records.SCHEMA, rows, keys=["property_key"])
        model(ctx)
    found = sum(1 for row in rows if row.get("source"))
    return f"{len(rows)} looked up, {found} found"


def load(ctx):
    with warehouse.connect() as con:
        count = warehouse.replace_rows(con, "raw.listings", RAW_SCHEMA, ctx["rows"],
                                       keys=["run_date", "source"])
    return f"{count} rows"


def model(ctx):
    """The selector also rebuilds the rates models, so they need their own setting too."""
    loan_amounts = settings.read(settings.CONFIGS / "rates" / "rates.yml")["loan_amounts"]
    return flow.dbt_build("+path:models/homes", {"loan_amounts": loan_amounts, **ctx["assumptions"]})


def check_assumptions(assumptions):
    """dbt ignores a name it does not know, so a typo would silently change nothing."""
    unknown = set(assumptions) - set(settings.read(ROOT / "dbt" / "dbt_project.yml")["vars"])
    if unknown:
        raise SetupError(f"Unknown assumptions: {', '.join(sorted(unknown))}. See vars in dbt/dbt_project.yml.")
    return assumptions


def run(output_dir, config_path=settings.CONFIGS / "homes" / "buy_box.yml", input_dir=None, sample=False,
        session=None, rates_client=None, records_client=None, now=rentcast.local_now):
    """Listings come from sample_data (sample), from saved files (input_dir), or from RentCast (neither).

    session, rates_client, records_client and now are for tests: no test ever calls a real service.
    """
    config = settings.read(config_path)
    ctx = {"box": config["buy_box"], "assumptions": check_assumptions(config.get("assumptions") or {}),
           "far": far_towns((config.get("assumptions") or {}).get("max_minutes_to_midtown", 40)),
           "output": Path(output_dir), "sample": sample, "gaps": [], "rates_client": rates_client, "now": now,
           "records_client": records_client or PoliteClient(min_delay=1.0),
           "hand_checked": SAMPLE_DIR / "checked.csv" if sample else
           Path(input_dir) / "checked.csv" if input_dir else HAND_CHECKED}
    if sample or input_dir:
        ctx["input"], collect = SAMPLE_DIR if sample else Path(input_dir), collect_files
        if not ctx["input"].is_dir():
            raise SetupError(f"Folder not found: {ctx['input']}")
    else:
        # Check the towns and the key before the first step, so a setup problem costs nothing.
        limits, collect = config["rentcast"], collect_rentcast
        ctx["cities"], ctx["max_lookups"] = states_for(config.get("cities") or []), limits["max_lookups_per_run"]
        key = settings.require_key("RENTCAST_API_KEY", "Real listings come from the RentCast API, and the key is free")
        ctx["rentcast"] = rentcast.RentCast(key, limits["max_requests_per_31_days"], session=session, now=now)
    steps = [("rates", refresh_rates), ("collect", collect), ("by hand", hand_checks), ("load", load),
             ("records table", public_records_table), ("model", model), ("records", public_records),
             ("report", report.write)]
    return flow.run_steps("homes", steps, ctx)
