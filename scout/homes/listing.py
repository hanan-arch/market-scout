"""The one shape every listing source has to produce."""
import re
from dataclasses import asdict, dataclass

STREET_WORDS = {"avenue": "ave", "street": "st", "road": "rd", "place": "pl",
                "boulevard": "blvd", "terrace": "ter", "north": "n", "south": "s",
                "east": "e", "west": "w"}


@dataclass
class Listing:
    source: str
    source_id: str
    address: str
    city: str
    units: int
    beds: int | None
    price: int
    annual_tax: float | None = None
    posted_rent: float | None = None   # monthly, whole building
    landlord_heat: bool = True            # assume the worse case when unknown
    listed_on: str | None = None
    link: str | None = None
    year_built: int | None = None
    market_rent: float | None = None      # monthly, whole building, when the source knows better than our town average
    sold_price_nearby: float | None = None
    renovation_per_unit: float | None = None
    latitude: float | None = None
    longitude: float | None = None

    def to_row(self, run_date):
        return {"run_date": run_date, **asdict(self),
                "property_key": property_key(self.address, self.city)}


def property_key(address, city):
    """Same building, different site, same key: '12 EXAMPLE AVENUE' == '12 Example Ave.'"""
    words = re.sub(r"[^a-z0-9 ]", "", f"{address} {city}".lower()).split()
    return "-".join(STREET_WORDS.get(word, word) for word in words)


def to_number(text):
    """'$899,000' -> 899000. Blank or junk -> None."""
    if text is None:
        return None
    cleaned = re.sub(r"[^0-9.]", "", str(text))
    return float(cleaned) if cleaned and cleaned != "." else None
