"""LoopNet: reads a saved results page (HTML listing cards).

Written for the invented page in sample_data/ and never tried on a real saved page,
so expect to adjust the field names. This is the only file to touch.
"""
from html.parser import HTMLParser

from scout.homes.listing import Listing, to_number


class _Cards(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cards, self._field = [], None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "article" and "data-id" in attrs:
            self.cards.append({"id": attrs["data-id"]})
        elif "data-field" in attrs and self.cards:
            self._field = attrs["data-field"]

    def handle_data(self, data):
        if self._field:
            self.cards[-1][self._field] = data.strip()
            self._field = None


def parse(text):
    reader = _Cards()
    reader.feed(text)
    listings = []
    for card in reader.cards:
        price, units = to_number(card.get("price")), to_number(card.get("units"))
        if not price or not units:      # "Price undisclosed"
            continue
        listings.append(Listing(
            source="loopnet", source_id=card["id"], address=card["address"], city=card["city"],
            units=int(units), beds=None, price=int(price),
            annual_tax=to_number(card.get("tax")), listed_on=card.get("listed") or None))
    return listings
