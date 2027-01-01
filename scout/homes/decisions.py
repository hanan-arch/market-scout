"""What the team decided: pass, watch, tour or offer. One CSV that you or the settings page writes."""
import csv

from scout.core.settings import SetupError
from scout.homes.listing import property_key

CHOICES = ("pass", "watch", "tour", "offer")
COLUMNS = ("address", "city", "decision", "note", "decided_on")
SCHEMA = {"line": "integer", "property_key": "varchar", "decision": "varchar", "note": "varchar",
          "decided_on": "varchar"}


def read(path):
    """The file's rows. A typo stops the run: a decision must not get lost quietly."""
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as file:
        rows = [{name: (value or "").strip() for name, value in row.items() if name} for row in csv.DictReader(file)]
    for line, row in enumerate(rows, start=2):
        if row.get("decision") not in CHOICES:
            raise SetupError(f"{path.name} line {line}: decision has to be one of {', '.join(CHOICES)}.")
    return rows


def for_warehouse(path):
    return [{"line": line, "property_key": property_key(row["address"], row["city"]), "decision": row["decision"],
             "note": row.get("note", ""), "decided_on": row.get("decided_on", "")}
            for line, row in enumerate(read(path))]


def save(path, address, city, decision, note, today):
    """Add or replace one building's decision. An empty decision removes it."""
    key = property_key(address, city)
    rows = [row for row in read(path) if property_key(row["address"], row["city"]) != key]
    if decision:
        rows.append({"address": address, "city": city, "decision": decision, "note": note, "decided_on": today})
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".tmp")
    with open(draft, "w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, COLUMNS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    draft.replace(path)       # all or nothing, so a crash never leaves half a file
