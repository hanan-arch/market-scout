"""Public CSV files from FRED: mortgage rates, and two series that give them context."""
import csv
import io
from datetime import date

HEADLINE = "MORTGAGE30US"       # the one series a run cannot do without
SERIES = {"MORTGAGE30US": "30-year fixed", "MORTGAGE15US": "15-year fixed"}     # Freddie Mac's weekly survey
TREASURY = "DGS10"              # 10-year Treasury yield, daily (Federal Reserve Board)
LENDING = "SUBLPDRCSM"          # net % of banks tightening standards for apartment building loans, quarterly
# Markets and housing, shown next to the rate: (name, how to print it, lowest and highest believable value)
INDICATORS = {
    "SP500": ("S&P 500", "level", (500, 100_000)),
    "CSUSHPINSA": ("US home prices (Case-Shiller index)", "level", (50, 2_000)),
    "NYXRSA": ("New York area home prices (Case-Shiller index)", "level", (50, 2_000)),
    "MSPUS": ("US median home sale price", "dollars", (10_000, 5_000_000)),
    "MSACSR": ("Months of new homes for sale", "months", (0, 40)),
    "HOUST": ("New homes started, thousands a year", "level", (100, 5_000)),
    "RRVRUSQ156N": ("US rental vacancy rate", "percent", (0, 25)),
}
CONTEXT = {TREASURY: "10-year Treasury", LENDING: "Fed survey of apartment lending",
           **{series: name for series, (name, _, _) in INDICATORS.items()}}
LIMITS = {LENDING: (-100, 100),     # everything not listed is an interest rate: above 0, below 25
          **{series: limits for series, (_, _, limits) in INDICATORS.items()}}
URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
PAGE = "https://fred.stlouisfed.org/series/{series}"     # for people: notes, credit and terms


def parse(text, series):
    rows = []
    low, high = LIMITS.get(series, (0, 25))
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames != ["observation_date", series]:
        raise ValueError(f"{series}: expected a FRED CSV, got {text[:60]!r}")
    for row in reader:
        value = row[series].strip()
        if value in ("", "."):          # FRED writes "." or nothing for a missing day or week
            continue
        number = float(value)
        if not (low < number < high):
            raise ValueError(f"{series} {row['observation_date']}: {number} is not a believable value")
        rows.append({"series": series, "week_ending": date.fromisoformat(row["observation_date"]),
                     "rate_pct": number})
    if not rows:
        raise ValueError(f"{series}: FRED sent no values")
    return rows
