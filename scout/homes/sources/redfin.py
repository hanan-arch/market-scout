"""Redfin: reads the CSV you get from 'Download all' on a saved search.

UNITS, ANNUAL TAX and MONTHLY RENT are not in that download. They are extra
columns filled in during research; a row without UNITS is skipped.
"""
import csv
import io

from scout.homes.listing import Listing, to_number


def parse(text):
    listings, rows = [], csv.DictReader(io.StringIO(text))
    # the real header is a sentence: "URL (SEE https://... FOR INFO ON PRICING)"
    link_column = next((name for name in rows.fieldnames or [] if name.startswith("URL")), None)
    for row in rows:
        link = row.get(link_column) or ""
        units, price = to_number(row.get("UNITS")), to_number(row["PRICE"])
        if not units or not price:
            continue
        beds = to_number(row["BEDS"])
        listings.append(Listing(
            source="redfin", source_id=row["MLS#"], address=row["ADDRESS"], city=row["CITY"],
            units=int(units), beds=int(beds) if beds else None, price=int(price),
            annual_tax=to_number(row.get("ANNUAL TAX")),
            posted_rent=to_number(row.get("MONTHLY RENT")),
            listed_on=row.get("LISTED ON") or None,
            link=link if link.startswith("https://") else None))
    return listings
