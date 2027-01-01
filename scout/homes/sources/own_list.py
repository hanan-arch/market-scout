"""Your own list: one CSV in this project's own shape, from a spreadsheet or from any tool you run yourself.

Only address, city, units and price are required. The rest makes the answer better, and a blank means "not known":
  market_rent          monthly, whole building. A local number beats our town average
  sold_price_nearby    what similar buildings sold for, scaled to this one
  renovation_per_unit  what this building needs, instead of the usual budget
  latitude, longitude  lets the public records step find the building
"""
import csv
import io

from scout.homes.listing import Listing, to_number


def parse(text):
    listings = []
    for row in csv.DictReader(io.StringIO(text)):
        number = {name: to_number(row.get(name)) for name in (
            "units", "price", "beds", "annual_tax", "posted_rent", "year_built", "market_rent", "sold_price_nearby",
            "renovation_per_unit", "latitude")}
        if not number["units"] or not number["price"]:
            continue
        link = row.get("link") or ""
        listings.append(Listing(
            source=row.get("source") or "my list", source_id=row.get("source_id") or f"{row['address']}, {row['city']}",
            address=row["address"], city=row["city"], units=int(number["units"]), price=int(number["price"]),
            beds=int(number["beds"]) if number["beds"] else None, annual_tax=number["annual_tax"],
            posted_rent=number["posted_rent"], landlord_heat=(row.get("landlord_heat") or "yes").lower() != "no",
            listed_on=row.get("listed_on") or None, link=link if link.startswith("https://") else None,
            year_built=int(number["year_built"]) if number["year_built"] else None, market_rent=number["market_rent"],
            sold_price_nearby=number["sold_price_nearby"], renovation_per_unit=number["renovation_per_unit"],
            latitude=number["latitude"],
            longitude=float(row["longitude"]) if row.get("longitude") else None))       # west of London: negative
    return listings
