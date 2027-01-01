"""Rents you know better than the listing: one CSV the settings page writes, next to your decisions."""
import csv

from scout.core.settings import SetupError
from scout.homes.listing import property_key

COLUMNS = ("address", "city", "monthly_rent")


def read(path):
    """{property_key: (address, city, monthly rent for the whole building)}. A typo stops the run."""
    if not path.exists():
        return {}
    found = {}
    with open(path, encoding="utf-8-sig", newline="") as file:
        for line, row in enumerate(csv.DictReader(file), start=2):
            try:
                rent = float(row["monthly_rent"])
                if not 0 < rent < 1_000_000:
                    raise ValueError
            except (TypeError, ValueError, KeyError):
                raise SetupError(f"{path.name} line {line}: monthly_rent has to be an amount above 0.") from None
            found[property_key(row["address"], row["city"])] = (row["address"], row["city"], rent)
    return found


def save(path, address, city, rent):
    """Add or replace one building's rent. No rent removes it."""
    rows = read(path)
    rows.pop(property_key(address, city), None)
    if rent:
        rows[property_key(address, city)] = (address, city, rent)
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".tmp")
    with open(draft, "w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(COLUMNS)
        writer.writerows(rows.values())
    draft.replace(path)
