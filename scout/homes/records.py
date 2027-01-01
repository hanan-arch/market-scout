"""Public property records: how many units are legal, open violations, the tax bill, the last sale.

  New Jersey  the state tax list (MOD-IV)
  New York    city lot data (PLUTO), deeds (ACRIS) and housing violations (HPD)

Open government data, no key. About the building only: owner names are never asked for.
The map point of a listing can land on the lot next door, so a record counts only if the house number matches.
"""
import json
import re
from datetime import date
from urllib.parse import urlencode

NYC = "https://data.cityofnewyork.us/resource/"
NJ = "https://maps.nj.gov/arcgis/rest/services/Framework/Cadastral/MapServer/0/query"
NEARBY = 0.0004         # degrees, about 40 meters
SCHEMA = {
    "property_key": "varchar", "checked_on": "date", "source": "varchar", "legal_units": "integer",
    "units_are_certain": "boolean", "violations": "integer", "violations_hazardous": "integer",
    "annual_tax": "double", "bought_on": "date", "bought_price": "double",
}


def fetch(client, url, params):
    return json.loads(client.text(f"{url}?{urlencode(params)}"))


def house_numbers(address):
    """'12-14 Main St' -> {'1214', '12', '14'}, so a range matches either number."""
    match = re.match(r"\s*(\d+)(?:\s*[-/ ]\s*(\d+)\b)?", address or "")
    if not match:
        return set()
    first, second = match.groups()
    return {first, second, first + second} if second else {first}


def same_building(ours, theirs):
    return bool(house_numbers(ours) & house_numbers(theirs))


def whole(value):
    return int(float(value)) if value not in (None, "") else None


def new_jersey(client, address, latitude, longitude):
    fields = "PROP_LOC,BLDG_DESC,DWELL,LAST_YR_TX,DEED_DATE,SALE_PRICE"
    found = fetch(client, NJ, {
        "geometry": f"{longitude},{latitude}", "geometryType": "esriGeometryPoint", "inSR": 4326, "f": "json",
        "spatialRel": "esriSpatialRelIntersects", "returnGeometry": "false", "outFields": fields})
    if "error" in found:
        raise ValueError("the New Jersey tax list answered with an error")
    lots = [item["attributes"] for item in found.get("features", [])]
    lot = next((lot for lot in lots if same_building(address, lot["PROP_LOC"])), None)
    if not lot:
        return None
    units, certain = units_from_description(lot["BLDG_DESC"] or ""), True
    if units is None:
        units, certain = lot["DWELL"] or None, False         # this field is often incomplete
    price = lot["SALE_PRICE"] or 0
    return {"source": "New Jersey tax list", "legal_units": units, "units_are_certain": certain,
            "annual_tax": lot["LAST_YR_TX"] or None, "bought_on": deed_date(lot["DEED_DATE"]),
            "bought_price": price if price > 10_000 else None}       # $1 deeds are between relatives


def units_from_description(text):
    """'3F-6U' -> 6, '2F-2U-H/3F-6U' -> 8, '4 FAM' -> 4. None when it does not say."""
    counts = [int(n) for n in re.findall(r"(?<![A-Z0-9])(\d{1,2})U", text.upper())]
    family = re.search(r"(\d{1,2})[- ]?FAM|(\d{1,2})\)?\s*APTS?", text.upper())
    return sum(counts) or (int(family.group(1) or family.group(2)) if family else None)


def deed_date(text):
    """'220110' -> '2022-01-10'."""
    if not re.fullmatch(r"\d{6}", (text or "").strip()):
        return None
    year, month, day = (int(text.strip()[i:i + 2]) for i in (0, 2, 4))
    try:
        return date((1900 if year > 40 else 2000) + year, month, day).isoformat()
    except ValueError:
        return None


def new_york_city(client, address, latitude, longitude):
    lots = fetch(client, NYC + "64uk-42ks.json", {
        "$select": "borocode,block,lot,address,unitsres", "$limit": 60,
        "$where": f"latitude between {latitude - NEARBY} and {latitude + NEARBY} "
                  f"AND longitude between {longitude - NEARBY} and {longitude + NEARBY}"})
    lot = next((lot for lot in lots if same_building(address, lot.get("address"))), None)
    if not lot:
        return None
    borough, block, number = lot["borocode"], whole(lot["block"]), whole(lot["lot"])
    violations = {row["class"]: whole(row["n"]) for row in fetch(client, NYC + "wvxf-dwi5.json", {
        "$select": "class,count(*) as n", "$group": "class",
        "$where": f"boroid='{borough}' AND block='{block}' AND lot='{number}' AND violationstatus='Open'"})}
    bought_on, bought_price = last_deed(client, borough, block, number)
    return {"source": "New York City records", "legal_units": whole(lot.get("unitsres")) or None,
            "units_are_certain": True, "violations": sum(violations.values()),
            "violations_hazardous": violations.get("C", 0), "bought_on": bought_on, "bought_price": bought_price}


def last_deed(client, borough, block, lot):
    papers = fetch(client, NYC + "8h5j-fqxa.json", {
        "borough": borough, "block": block, "lot": lot, "$select": "document_id", "$limit": 300})
    if not papers:
        return None, None
    ids = ",".join(sorted({f"'{paper['document_id']}'" for paper in papers}))
    deeds = fetch(client, NYC + "bnx9-e6tj.json", {
        "$where": f"document_id in({ids}) AND doc_type in('DEED','DEEDO') AND document_amt > 10000",
        "$select": "document_date,document_amt", "$order": "document_date DESC", "$limit": 1})
    return (deeds[0]["document_date"][:10], float(deeds[0]["document_amt"])) if deeds else (None, None)


OFFICES = {"nj": new_jersey, "nyc": new_york_city}
