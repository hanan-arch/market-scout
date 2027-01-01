"""What car are we hunting for? Read from YAML, with optional command-line overrides."""
from dataclasses import dataclass, field

from scout.core import settings


@dataclass
class Criteria:
    name: str
    make: str
    model: str                                   # e.g. "GLE 450"
    exclude: list = field(default_factory=list)  # variants that share the name, e.g. "GLE 450e"
    max_monthly: float | None = None          # all-in, per month
    max_effective_pct: float = 1.0               # all-in monthly cost as % of MSRP
    standout_pct: float = 0.78                   # a deal this good is flagged
    min_miles_per_year: int = 0
    regions: list = field(default_factory=list)  # empty = anywhere
    allow_demo: bool = True
    window_minutes: int = 75                     # hourly runs + 15 minutes of overlap
    variants: list = field(default_factory=list)       # other names that also count, e.g. "GLE 450e"
    cheap_variants: list = field(default_factory=list) # mention these only when they reach the standout level
    wanted_colors: list = field(default_factory=list)  # worth a look even when the price is too high
    wanted_words: list = field(default_factory=list)   # the same for equipment, e.g. "night package"
    tax_rate: float | None = None                # your sales tax, to estimate prices posted before tax
    benchmark: dict | None = None                # a signed deal: msrp, monthly, due_at_signing, term_months
    model_years: list = field(default_factory=list)    # for recalls and fuel economy; empty = this year
    recall_models: list = field(default_factory=list)  # NHTSA's names for the model, if they differ


def load(path, **overrides):
    values = settings.read(path)
    given = {key: value for key, value in overrides.items() if value is not None}
    if "make" in given or "model" in given:      # a different car: old exclusions do not apply
        values["exclude"] = []
        for stale in ("variants", "cheap_variants", "recall_models", "benchmark"):
            values.pop(stale, None)
        values["name"] = f"{given.get('make', values['make'])} {given.get('model', values['model'])}"
    return Criteria(**{**values, **given})
