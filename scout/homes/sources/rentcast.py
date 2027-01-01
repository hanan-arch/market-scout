"""RentCast: a documented, key-based API for listings and property records.

A listing has a price and bedrooms but no unit count or tax bill. Those come from the
property record, which costs one more request per building. The free plan is 50 requests a
month and extra ones are billed, so this file is mostly about not spending them:

  - every answer is saved on disk: a search for the day, a property record for good
  - every request is written to a log before it is sent, and the log enforces a hard limit
  - nothing is ever retried
"""
import fcntl
import json
import os
import re
from collections import Counter
from datetime import datetime, timedelta

import requests

from scout.core.http import USER_AGENT
from scout.core.settings import ROOT
from scout.homes.listing import Listing

BASE_URL = "https://api.rentcast.io/v1"
CACHE_DIR = ROOT / ".cache" / "rentcast"
WINDOW = timedelta(days=31)     # as long as the longest month, so no billing month can go over
PAGE_SIZE = 500                 # the most RentCast sends in one answer
REFUSALS = {
    401: "RentCast did not accept the key (401), check RENTCAST_API_KEY in .env",
    403: "RentCast says the plan is not active (403), check the account's billing page",
    429: "RentCast asked us to slow down (429), try again later",
}


class RentCastError(Exception):
    """One request did not work. The message is safe to show: it never holds the key."""


def local_now():
    return datetime.now().astimezone()


def slug(*parts):
    """A readable file name: ("Newark", "NJ") -> "newark-nj"."""
    return re.sub(r"[^a-z0-9]+", "-", " ".join(str(part) for part in parts).lower()).strip("-")


class RentCast:
    def __init__(self, key, max_requests, session=None, now=local_now):
        self.key, self.max_requests, self.now = key.strip(), int(max_requests), now
        self.session = session or requests.Session()
        self.cache_dir = CACHE_DIR
        self.sent = 0           # requests sent by this run
        self.stopped = None     # why we stopped calling, once a refusal or the limit says so

    def search(self, city, state, box):
        """Active listings in one city. The same search on the same day is free."""
        types = ["Multi-Family"] if box["min_units"] <= 4 else []       # 2 to 4 units
        types += ["Apartment"] if box["max_units"] >= 5 else []         # 5 units or more
        params = {"city": city, "state": state, "propertyType": "|".join(types), "status": "Active",
                  "price": f"{box['min_price']}:{box['max_price']}", "limit": PAGE_SIZE}
        name = slug(city, state, params["price"], *types)
        return self._get("/listings/sale", params, self._search_folder() / f"{name}.json")

    def property_record(self, address):
        """Unit count and tax bills for one address, or {} when RentCast has no record."""
        records = self._get("/properties", {"address": address}, self._record_file(address))
        return records[0] if records else {}

    def has_record(self, address):
        return self._record_file(address).exists()

    def _search_folder(self):
        return self.cache_dir / "listings" / self.now().date().isoformat()

    def _record_file(self, address):
        return self.cache_dir / "properties" / f"{slug(address)}.json"

    def _get(self, path, params, cache_file):
        if cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))
        if self.stopped:
            raise RentCastError(self.stopped)
        self._count_request(path)
        try:
            # A redirect would be a second request, and would carry the key to another address.
            response = self.session.get(BASE_URL + path, params=params, timeout=30, allow_redirects=False,
                                        headers={"X-Api-Key": self.key, "User-Agent": USER_AGENT})
        except requests.RequestException as error:
            raise RentCastError(f"no answer from RentCast ({type(error).__name__})") from None
        if response.status_code in REFUSALS:
            self.stopped = REFUSALS[response.status_code]
            raise RentCastError(self.stopped)
        items = self._read(response)
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        draft = cache_file.with_suffix(".tmp")
        draft.write_text(json.dumps(items), encoding="utf-8")
        draft.replace(cache_file)
        return items

    @staticmethod
    def _read(response):
        if response.status_code == 404:     # the docs do not say how "nothing found" looks: accept 404 and []
            return []
        if response.status_code != 200:
            raise RentCastError(f"RentCast answered {response.status_code}")
        try:
            items = response.json()
        except ValueError:
            items = None
        if not isinstance(items, list):
            raise RentCastError("RentCast sent something that is not a list")
        return items

    def _count_request(self, path):
        """Refuse when the limit is used up. Otherwise log the request first, so a crash cannot undercount."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        with open(self.cache_dir / "requests.log", "a+", encoding="utf-8") as log:
            fcntl.flock(log, fcntl.LOCK_EX)     # two runs at the same time share one count
            log.seek(0)
            if sum(self._is_recent(line) for line in log) >= self.max_requests:
                self.stopped = f"the limit of {self.max_requests} requests in 31 days is used up"
                raise RentCastError(self.stopped)
            log.write(f"{self.now().isoformat()} {path}\n")
            log.flush()
            os.fsync(log.fileno())
        self.sent += 1

    def _is_recent(self, line):
        try:
            return datetime.fromisoformat(line.split()[0]) > self.now() - WINDOW
        except (IndexError, ValueError, TypeError):
            return True     # a line we cannot read counts, to stay on the safe side


def latest_tax(record):
    """{"2024": {"year": 2024, "total": 9000}, "2025": {...}} -> the newest bill that has a total."""
    bills = [bill for bill in (record.get("propertyTaxes") or {}).values() if bill and bill.get("total")]
    return max(bills, key=lambda bill: bill["year"])["total"] if bills else None


def to_listing(item, record, city):
    return Listing(
        source="rentcast", source_id=item["id"], address=item["addressLine1"],
        city=city,      # the city we asked for: RentCast may spell it differently, and the rents join on it
        units=int(record["features"]["unitCount"]), beds=item.get("bedrooms") or record.get("bedrooms"),
        price=int(item["price"]), annual_tax=latest_tax(record),
        listed_on=(item.get("listedDate") or "")[:10] or None)


def price_per_bedroom(item):
    return item["price"] / (item.get("bedrooms") or 0.01)       # no bedroom count: look it up last


def search_cities(client, cities, box):
    """{"Newark": "NJ"} -> [(city, item)] inside the price range, and a list of gaps."""
    found, missed, gaps, incomplete = {}, {}, [], 0
    for city, state in cities.items():
        try:
            items = client.search(city, state, box)
        except RentCastError as error:
            missed.setdefault(str(error), []).append(city)
            continue
        if len(items) >= PAGE_SIZE:
            gaps.append(f"{city}: RentCast sent {PAGE_SIZE} listings, its maximum, so some may be missing")
        for item in items:
            if not all(item.get(field) for field in ("id", "price", "addressLine1", "formattedAddress")):
                incomplete += 1
            elif box["min_price"] <= item["price"] <= box["max_price"]:
                found.setdefault(item["id"], (city, item))
    gaps += [f"not searched: {', '.join(names)} ({reason})" for reason, names in missed.items()]
    if incomplete:
        gaps.append(f"listings without a price or an address: {incomplete}")
    return list(found.values()), gaps


def collect(client, cities, box, max_lookups):
    """Search every city, then look up unit counts, cheapest per bedroom first. Returns (listings, gaps)."""
    found, gaps = search_cities(client, cities, box)
    listings, waiting, no_units, lookups = [], Counter(), 0, 0
    for city, item in sorted(found, key=lambda pair: price_per_bedroom(pair[1])):
        address = item["formattedAddress"]
        if not client.has_record(address) and not client.stopped:
            if lookups >= max_lookups:
                waiting[f"{max_lookups} lookups per run"] += 1
                continue
            lookups += 1
        try:
            record = client.property_record(address)
        except RentCastError as error:
            waiting[str(error)] += 1
            continue
        if (record.get("features") or {}).get("unitCount"):
            listings.append(to_listing(item, record, city))
        else:
            no_units += 1
    gaps += [f"listings not looked up yet: {count} ({reason})" for reason, count in waiting.items()]
    if no_units:
        gaps.append(f"listings with no unit count at RentCast: {no_units}")
    return listings, gaps
