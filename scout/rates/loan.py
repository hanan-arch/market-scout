"""Your own mortgage, kept in inbox/loan.yml. That folder is never committed, so the details stay on this computer."""
from datetime import date

import yaml

from scout.core import warehouse

FILE = warehouse.ROOT / "inbox" / "loan.yml"
LIMITS = {"amount": (1_000, 100_000_000), "rate": (0.1, 25), "years": (1, 40)}


def check(values):
    """Text from a form or the file -> (loan, errors). An empty field is left out."""
    loan, errors = {}, {}
    for name, value in values.items():
        text = str(value if value is not None else "").strip().replace(",", "").replace("$", "").replace("%", "")
        if not text:
            continue
        try:
            if name == "date":
                loan[name] = date.fromisoformat(text)
            elif name in LIMITS:
                low, high = LIMITS[name]
                number = float(text)
                if not low <= number <= high:
                    raise ValueError
                loan[name] = int(number) if name != "rate" else number
        except ValueError:
            errors[name] = "Use a date like 2020-01-31." if name == "date" else \
                f"Use a number from {LIMITS[name][0]:,} to {LIMITS[name][1]:,}."
    return loan, errors


def read(path=None):
    path = path or FILE
    if not path.is_file():
        return {}
    values = yaml.safe_load(path.read_text(encoding="utf-8"))
    return check(values)[0] if isinstance(values, dict) else {}


def save(loan, path=None):
    path = path or FILE
    if not loan:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(loan, sort_keys=False), encoding="utf-8")
