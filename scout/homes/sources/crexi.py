"""Crexi: reads a saved JSON export of search results.

Written for the invented export in sample_data/ and never tried on a real one.
"""
import json

from scout.homes.listing import Listing


def parse(text):
    listings = []
    for item in json.loads(text)["data"]:
        if not item.get("askingPrice") or not item.get("units"):
            continue
        listings.append(Listing(
            source="crexi", source_id=str(item["id"]), address=item["address"]["street"],
            city=item["address"]["city"], units=int(item["units"]), beds=item.get("bedrooms"),
            price=int(item["askingPrice"]), annual_tax=item.get("annualTaxes"),
            posted_rent=item.get("monthlyRent"),
            landlord_heat=item.get("heatPaidBy", "landlord") == "landlord",
            listed_on=item.get("listedOn")))
    return listings
