"""Useful facts about the car from free official sources. No account, no key.

- NHTSA recalls: https://www.nhtsa.gov/nhtsa-datasets-and-apis
- EPA fuel economy: https://www.fueleconomy.gov/feg/ws/
- Average bank rate for a new car loan, Federal Reserve G.19: https://www.federalreserve.gov/releases/g19/current/

Answers are kept for a week in .cache/. Sample runs read invented values and make no calls.
A source that fails is named in the report and never stops the run.
"""
import json
import logging
import os
import re
import time
from pathlib import Path
from urllib.parse import quote

import requests

from scout.core.message import Section
from scout.core.settings import ROOT

log = logging.getLogger("scout")

RECALL_MODELS = "https://api.nhtsa.gov/products/vehicle/models?modelYear={year}&make={make}&issueType=r"
RECALLS = "https://api.nhtsa.gov/recalls/recallsByVehicle?make={make}&model={model}&modelYear={year}"
MPG_MODELS = "https://www.fueleconomy.gov/ws/rest/vehicle/menu/model?year={year}&make={make}"
MPG_OPTIONS = "https://www.fueleconomy.gov/ws/rest/vehicle/menu/options?year={year}&make={make}&model={model}"
MPG_VEHICLE = "https://www.fueleconomy.gov/ws/rest/vehicle/{id}"
LOAN_PAGE = "https://www.federalreserve.gov/releases/g19/current/"
MAKE_NAMES = {"mercedes": "Mercedes-Benz", "chevy": "Chevrolet", "vw": "Volkswagen"}
LOAN_MONTHS = 60
KEEP_SECONDS = 7 * 24 * 3600
SAMPLE = ROOT / "sample_data" / "cars" / "facts.json"


def fetch(url):
    """One call to a documented public API. A refusal is an answer: it is raised, not worked around."""
    response = requests.get(url, timeout=20, headers={"User-Agent": "market-scout/1.0 (personal research project)",
                                                      "Accept": "application/json, text/html"})
    if response.status_code == 400 and '"results":[]' in response.text:
        return response.text                          # NHTSA answers "400" when it simply has nothing
    response.raise_for_status()
    return response.text


def _cached(url, get):
    folder = Path(os.environ.get("SCOUT_CARS_CACHE") or ROOT / ".cache" / "cars")
    path = folder / (re.sub(r"\W+", "_", url.split("://")[1]) + ".txt")
    if path.exists() and time.time() - path.stat().st_mtime < KEEP_SECONDS:
        return path.read_text(encoding="utf-8")
    text = get(url)
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return text


def _plain(name):
    return re.sub(r"[^A-Z0-9]", "", name.upper())


def same_model(theirs, model, also=()):
    """"GLE450 4MATIC" and "GLE-CLASS" are a GLE 450. "AMG GLE53" and "GLE350" are not."""
    theirs, ours = _plain(theirs), _plain(model)
    family = re.match(r"[A-Z]+(?=\d{3})", ours)          # GLE450 is also listed under the whole GLE line
    return (theirs.startswith(ours) or theirs in {_plain(name) for name in also}
            or bool(family) and theirs in (family[0], family[0] + "CLASS"))


def recall_names(models, also, listed):
    """The names worth asking NHTSA about. Its list of models with recalls is not complete, so ask by name too."""
    names = {_plain(name) for name in models} | {name.split()[0].upper() for name in models}
    names |= {name.upper() for name in also}
    return sorted(names | {name for name in listed if any(same_model(name, model, also) for model in models)})


def recalls(make, models, years, also, get):
    found = {}
    for year in years:
        listed = json.loads(_cached(RECALL_MODELS.format(year=year, make=quote(make)), get))["results"]
        for name in recall_names(models, also, [row["model"] for row in listed]):
            url = RECALLS.format(year=year, make=quote(make), model=quote(name))
            for row in json.loads(_cached(url, get))["results"]:
                found[(year, row["NHTSACampaignNumber"])] = {
                    "year": year, "campaign": row["NHTSACampaignNumber"], "part": row["Component"],
                    "summary": row["Summary"], "park": bool(row.get("parkIt"))}
    return sorted(found.values(), key=lambda row: (not row["park"], -row["year"]))


def _items(text):
    """fueleconomy.gov gives one item as an object, several as a list, and none as null."""
    items = (json.loads(text) or {}).get("menuItem") or []
    return items if isinstance(items, list) else [items]


def economy(make, model, years, get, limit=4):
    rows = []
    for year in years:
        for entry in _items(_cached(MPG_MODELS.format(year=year, make=quote(make)), get)):
            name = entry["value"]
            if not _plain(name).startswith(_plain(model)) or "COUPE" in _plain(name) or len(rows) >= limit:
                continue
            options = _items(_cached(MPG_OPTIONS.format(year=year, make=quote(make), model=quote(name)), get))
            if options:
                car = json.loads(_cached(MPG_VEHICLE.format(id=options[0]["value"]), get))
                rows.append({"year": year, "model": name, "mpg": int(car["comb08"]),
                             "fuel_cost": int(car["fuelCost08"]), "electric_miles": int(car.get("rangeA") or 0)})
    return rows


def loan_rate(get):
    """The latest "New car loans, 60-month" figure from the G.19 table, and the period it covers."""
    page = _cached(LOAN_PAGE, get)
    table = page[:page.index("New car loans")]
    table = table[table.rindex("<thead"):table.rindex("</thead>")] if "</thead>" in table else ""
    row = re.search(rf"New car loans.*?{LOAN_MONTHS}-month\s*</th>(.*?)</tr>", page, re.S)
    columns = {m[1]: re.sub(r"<sup>.*?</sup>|<[^>]+>", "", m[2]).strip()
               for m in re.finditer(r'<th[^>]*id="(\w+4)"[^>]*>(.*?)</th>', table, re.S)}
    years = dict(re.findall(r'<th[^>]*id="(\w+3)"[^>]*>(\d{4})</th>', table))
    parents = dict(re.findall(r'<th[^>]*id="(\w+4)"[^>]*headers="(\w+3)"', table))
    values = re.findall(r'<td[^>]*headers="[^"]*?(\w+4) \w+"[^>]*>\s*([\d.]+)\s*</td>', row[1]) if row else []
    if not values:
        raise ValueError("the Federal Reserve table has changed")
    column, value = values[-1]                        # months the Board does not publish show "n.a."
    rate = float(value)
    if not 0 < rate < 30:
        raise ValueError(f"{rate} is not a loan rate")
    period = f"{columns.get(column, '')} {years.get(parents.get(column), '')}".strip()
    return {"rate": rate, "period": period or "latest"}


def collect(ctx):
    """The flow step. Leaves ctx["facts"], or None when turned off."""
    ctx["facts"] = None
    if ctx["sample"]:
        ctx["facts"] = json.loads(SAMPLE.read_text(encoding="utf-8"))
        for car in ctx["facts"]["economy"]:             # label the invented rating with the car searched for
            car["model"] = f"{ctx['criteria'].model} (invented)"
        return "invented values"
    if os.environ.get("SCOUT_CARS_FACTS") == "off":
        return "turned off"
    wanted, get = ctx["criteria"], ctx.get("get", fetch)
    make = MAKE_NAMES.get(wanted.make.lower(), wanted.make)
    years = wanted.model_years or [ctx["now"].year]
    found = {"recalls": None, "economy": None, "loan": None, "missing": [], "years": years}
    models = [wanted.model, *wanted.variants]
    for key, name, lookup in [
            ("recalls", "NHTSA recalls", lambda: recalls(make, models, years, wanted.recall_models, get)),
            ("economy", "EPA fuel economy", lambda: economy(make, wanted.model, years, get)),
            ("loan", "Federal Reserve loan rate", lambda: loan_rate(get))]:
        try:
            found[key] = lookup()
        except (requests.RequestException, ValueError, KeyError, TypeError) as error:
            log.warning("cars | %s not read: %s", name, error)
            found["missing"].append(name)
    ctx["facts"] = found
    return f"{len(found['recalls'] or [])} recalls, {len(found['economy'] or [])} fuel ratings" + (
        f", not read: {', '.join(found['missing'])}" if found["missing"] else "")


def buy_instead(found, msrp):
    """The loan payment for the same sticker price, to hold beside the lease. Not a like for like."""
    loan = found.get("loan")
    if not loan:
        return None
    monthly_rate = loan["rate"] / 1200
    payment = msrp * monthly_rate / (1 - (1 + monthly_rate) ** -LOAN_MONTHS)
    return (f"a {LOAN_MONTHS}-month loan for the full MSRP at the average bank rate of {loan['rate']:.2f}% is "
            f"${payment:,.0f} a month before tax, and you would own the car")


def sections(found):
    """The facts as report and message sections."""
    rows = []
    if found["recalls"] is not None:
        years = ", ".join(str(year) for year in found["years"])
        rows += [(f"{r['year']} recall {r['campaign']}{', do not drive' if r['park'] else ''}",
                  f"{r['part'].lower()}. {r['summary'][:200]}") for r in found["recalls"][:5]]
        count = len(found["recalls"])
        rows.append((f"{count} recall campaign{'' if count == 1 else 's'}", f"found at NHTSA for model years {years}. "
                     "Model names vary there, so check the VIN at nhtsa.gov/recalls before you sign."))
    for car in found["economy"] or []:
        electric = f", {car['electric_miles']} miles on electricity" if car["electric_miles"] else ""
        rows.append((f"{car['year']} {car['model']}",
                     f"{car['mpg']} mpg combined{electric}, about ${car['fuel_cost']:,} a year in fuel (EPA)"))
    if found["loan"]:
        rows.append(("New car loan", f"{found['loan']['rate']:.2f}% average at banks, {LOAN_MONTHS} months, "
                     f"{found['loan']['period']} (Federal Reserve G.19)"))
    if found["missing"]:
        rows.append(("Not checked", ", ".join(found["missing"])))
    return [Section("About this car", rows=rows)] if rows else []
