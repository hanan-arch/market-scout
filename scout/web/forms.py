"""What can be changed on the settings page, and what counts as a valid value.

The YAML files in configs/ stay the single source of truth. A form only edits the fields
listed here, so anything else in the file is kept as it is.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Field:
    path: str                   # where it lives in the YAML, e.g. "buy_box.min_units"
    label: str
    kind: str                   # text, whole, number, percent, yes_no, words, wholes
    help: str = ""
    low: float | None = None
    high: float | None = None
    optional: bool = False


CARS = [
    ("Which car", [
        Field("make", "Make", "text", "For example BMW"),
        Field("model", "Model", "text", "As people write it, for example GLE 450 or X5"),
        Field("exclude", "Leave out", "words", "Variants that share the name, separated by commas", optional=True),
        Field("variants", "Also count", "words", "Other versions you would take, for example GLE 450e", optional=True),
        Field("wanted_colors", "Colors worth a look", "words", "Shown even when the price is too high", optional=True),
    ]),
    ("What counts as a deal", [
        Field("max_monthly", "Most you would pay a month", "number",
              "In dollars, with fees and money due at signing spread over the lease. Blank for no limit",
              50, 20_000, True),
        Field("max_effective_pct", "Highest monthly cost, % of MSRP", "number", "1.0 is a common rule of thumb",
              0.1, 5),
        Field("standout_pct", "Flag as a standout below, % of MSRP", "number", "", 0.1, 5),
        Field("min_miles_per_year", "Fewest miles a year", "whole", "", 0, 50_000),
        Field("regions", "States", "words", "Two-letter codes, separated by commas. Blank for anywhere", optional=True),
        Field("allow_demo", "Include demo and loaner cars", "yes_no"),
    ]),
    ("Each run", [
        Field("window_minutes", "Minutes to look back", "whole",
              "At least. After a missed run it goes back to the last finished one", 5, 10_080),
    ]),
]

HOMES = [
    ("Where and what to look at", [
        Field("cities", "Towns", "words", "Separated by commas. Each one needs a row in dbt/seeds/homes_markets.csv"),
        Field("buy_box.min_units", "Fewest units", "whole", "", 2, 8),
        Field("buy_box.max_units", "Most units", "whole", "", 2, 8),
        Field("buy_box.min_price", "Lowest price, $", "whole", "", 0, 100_000_000),
        Field("buy_box.max_price", "Highest price, $", "whole", "", 1, 100_000_000),
        Field("buy_box.min_units_far", "Fewest units, far towns", "whole",
              "For towns further from Midtown than the limit below", 2, 8),
        Field("buy_box.min_price_far", "Lowest price, far towns, $", "whole", "", 0, 100_000_000),
    ]),
    ("What the building has to earn", [
        Field("assumptions.target_cap_rate", "Cap rate, %", "percent", "Yearly income after costs, over the price",
              1, 30),
        Field("assumptions.target_cash_on_cash", "Cash-on-cash return, %", "percent", "", 0, 50),
        Field("assumptions.vacancy_rate", "Empty units, %", "percent", "", 0, 50),
        Field("assumptions.unposted_rent_ratio", "Today's rent when none is posted, % of market", "percent", "",
              30, 120),
        Field("assumptions.renovation_per_unit", "Renovation per unit, $", "whole", "", 0, 500_000),
        Field("assumptions.index_return", "Index fund return, %", "percent",
              "What the same cash would earn a year", 0, 30),
        Field("assumptions.price_growth", "Home prices rise, % a year", "percent", "", 0, 20),
    ]),
    ("What holds a deal back", [
        Field("assumptions.max_days_listed", "Most days on the market", "whole",
              "Older listings rate Low offer at best", 1, 3_650),
        Field("assumptions.max_minutes_to_midtown", "Most minutes to Midtown", "whole",
              "Buildings further away rate Low offer at best", 1, 600),
    ]),
    ("Listing requests", [
        Field("rentcast.max_requests_per_31_days", "Most requests in 31 days", "whole",
              "RentCast's free plan has 50 a month and bills for more", 1, 100_000),
        Field("rentcast.max_lookups_per_run", "Most property lookups a run", "whole", "", 0, 500),
    ]),
]

RATES = [
    ("Report", [
        Field("loan_amounts", "Loan sizes to show, $", "wholes", "Separated by commas", 1_000, 100_000_000),
        Field("history_weeks", "Weeks on the chart", "whole", "", 4, 2_600),
    ]),
]

FORMS = {"cars": CARS, "homes": HOMES, "rates": RATES}
ORDERED_PAIRS = [      # the first may not be larger than the second
    ("buy_box.min_units", "buy_box.max_units", "Fewest units is larger than most units"),
    ("buy_box.min_price", "buy_box.max_price", "Lowest price is larger than highest price"),
    ("buy_box.min_units_far", "buy_box.max_units", "Fewest units in far towns is larger than most units"),
    ("buy_box.min_price_far", "buy_box.max_price", "Lowest price in far towns is larger than highest price"),
    ("standout_pct", "max_effective_pct", "The standout level is above the highest monthly cost"),
]



def without(sections, prefixes):
    """The form minus the fields nobody here needs. A group left empty goes too."""
    kept = [(title, [f for f in fields if not f.path.startswith(prefixes)]) for title, fields in sections]
    return [(title, fields) for title, fields in kept if fields]


def get(values, path):
    for key in path.split("."):
        values = (values or {}).get(key)
    return values


def put(values, path, value):
    *parents, last = path.split(".")
    for key in parents:
        values = values.setdefault(key, {})
    values[last] = value


def to_text(field, value):
    """A stored value, the way the form shows it."""
    if value is None:
        return ""
    if field.kind in ("words", "wholes"):
        return ", ".join(str(item) for item in value)
    if field.kind == "percent":
        return f"{value * 100:.10g}"
    return str(value)


def _number(field, text):
    number = float(text.replace(",", "").replace("$", "").replace("%", ""))
    if field.kind in ("whole", "wholes") and number != int(number):
        raise ValueError("Use a whole number")
    if not (field.low is None or number >= field.low) or not (field.high is None or number <= field.high):
        raise ValueError(f"Use a number from {field.low:,} to {field.high:,}")
    return int(number) if field.kind in ("whole", "wholes") else number


def to_value(field, text):
    """What the person typed, as a stored value. Raises ValueError with a message to show."""
    text = text.strip()
    if field.kind == "yes_no":
        return text == "yes"
    if not text:
        if field.optional:
            return [] if field.kind in ("words", "wholes") else None
        raise ValueError("This cannot be blank")
    if field.kind == "text":
        return text
    if field.kind == "words":
        return [word.strip() for word in text.split(",") if word.strip()]
    try:
        if field.kind == "wholes":
            return [_number(field, part) for part in text.split(",") if part.strip()]
        number = _number(field, text)
    except ValueError as problem:
        known = str(problem).startswith("Use ")
        raise ValueError(str(problem) if known else "Use a number") from None
    return round(number / 100, 6) if field.kind == "percent" else number


def apply(sections, values, submitted):
    """Update `values` from a submitted form. Returns {path: message}; empty means all good."""
    errors = {}
    for _, fields in sections:
        for field in fields:
            try:
                put(values, field.path, to_value(field, submitted.get(field.path, "")))
            except ValueError as problem:
                errors[field.path] = str(problem)
    for low, high, message in ORDERED_PAIRS:
        pair = get(values, low), get(values, high)
        if None not in pair and not {low, high} & set(errors) and pair[0] > pair[1]:
            errors[high] = message
    return errors
