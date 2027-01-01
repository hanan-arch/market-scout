"""RentCast source, with a stand-in for the API. No test here makes a real request."""
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
import requests

from scout.core import settings, warehouse
from scout.core.http import SourceRefused
from scout.homes import flow
from scout.homes.sources import rentcast

KEY = "not-a-real-key-123"
BOX = {"min_units": 2, "max_units": 8, "min_price": 500_000, "max_price": 2_000_000}
START = datetime(2027, 1, 4, 9, tzinfo=UTC)


class Clock:
    def __init__(self):
        self.time = START

    def __call__(self):
        return self.time

    def forward(self, **step):
        self.time += timedelta(**step)


class Reply:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def json(self):
        return self.body


class FakeRentCast:
    """Answers like the API: listings by city, property records by address."""

    def __init__(self, listings=None, records=None, broken=None):
        self.listings, self.records = listings or {}, records or {}
        self.broken = broken or {}      # city or address -> status code, or an exception to raise
        self.calls = []

    def get(self, url, params, headers, timeout, allow_redirects):
        assert headers["X-Api-Key"] == KEY and not allow_redirects
        name = params.get("city") or params["address"]
        self.calls.append(name)
        problem = self.broken.get(name)
        if isinstance(problem, Exception):
            raise problem
        if problem:
            return Reply({"error": "no"}, problem)
        if url.endswith("/listings/sale"):
            return Reply(self.listings.get(name, []))
        return Reply([self.records[name]]) if name in self.records else Reply({}, 404)


def listing(number, city="Newark", price=700_000, bedrooms=6, **extra):
    street = f"{number} Example Ave"
    return {"id": f"{street}-{city}", "addressLine1": street, "formattedAddress": f"{street}, {city}, NJ 00000",
            "city": city.upper(), "state": "NJ", "propertyType": "Multi-Family", "bedrooms": bedrooms, "price": price,
            "listedDate": "2026-12-20T00:00:00.000Z", "status": "Active", **extra}


def record(units=3, **extra):
    return {"features": {"unitCount": units}, "propertyTaxes": {"2025": {"year": 2025, "total": 9_000}}, **extra}


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(rentcast, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setenv("RENTCAST_API_KEY", KEY)
    return tmp_path / "cache"


@pytest.fixture
def clock():
    return Clock()


def client(session, clock, limit=45):
    return rentcast.RentCast(KEY, limit, session=session, now=clock)


def test_the_limit_holds_across_runs_and_rolls_off_after_31_days(clock):
    api = FakeRentCast()
    for city in ("Newark", "Elizabeth"):
        client(api, clock, limit=2).search(city, "NJ", BOX)
    for _ in range(3):
        with pytest.raises(rentcast.RentCastError, match="limit of 2 requests"):
            client(api, clock, limit=2).search("Jersey City", "NJ", BOX)
    clock.forward(days=30, hours=23)
    with pytest.raises(rentcast.RentCastError):
        client(api, clock, limit=2).search("Jersey City", "NJ", BOX)
    assert len(api.calls) == 2
    clock.forward(hours=1)
    client(api, clock, limit=2).search("Jersey City", "NJ", BOX)
    assert len(api.calls) == 3


def test_a_request_is_counted_before_it_is_sent(clock, cache):
    class Crash:
        def get(self, *args, **kwargs):
            assert len((cache / "requests.log").read_text().splitlines()) == 1
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        client(Crash(), clock, limit=1).search("Newark", "NJ", BOX)
    with pytest.raises(rentcast.RentCastError, match="limit of 1 "):
        client(Crash(), clock, limit=1).search("Newark", "NJ", BOX)


def test_a_log_line_that_cannot_be_read_still_counts(clock, cache):
    cache.mkdir()
    (cache / "requests.log").write_text("garbage\n")
    with pytest.raises(rentcast.RentCastError, match="limit of 1 "):
        client(FakeRentCast(), clock, limit=1).search("Newark", "NJ", BOX)


def test_searches_are_free_for_the_day_and_property_records_for_good(clock):
    item = listing(1)
    api = FakeRentCast({"Newark": [item]}, {item["formattedAddress"]: record()})
    for _ in range(2):
        listings, gaps = rentcast.collect(client(api, clock), {"Newark": "NJ"}, BOX, 6)
        assert (len(listings), gaps) == (1, [])
    assert api.calls == ["Newark", item["formattedAddress"]]
    clock.forward(days=60)
    rentcast.collect(client(api, clock), {"Newark": "NJ"}, BOX, 6)
    assert api.calls == ["Newark", item["formattedAddress"], "Newark"]


def test_the_key_is_never_written_or_shown(clock, cache):
    item = listing(1)
    api = FakeRentCast({"Newark": [item]}, {item["formattedAddress"]: record()},
                       {"Elizabeth": requests.ConnectionError(f"failed with {KEY}")})
    _, gaps = rentcast.collect(client(api, clock), {"Newark": "NJ", "Elizabeth": "NJ"}, BOX, 6)
    files = [path for path in cache.rglob("*") if path.is_file()]
    assert len(files) == 3
    assert KEY not in "".join(path.read_text() + path.name for path in files) + "".join(gaps)


@pytest.mark.parametrize("status, words", [(401, "did not accept the key"), (403, "not active"), (429, "slow down")])
def test_a_refusal_stops_every_further_request(clock, status, words):
    api = FakeRentCast(broken={"Newark": status})
    listings, gaps = rentcast.collect(client(api, clock), {"Newark": "NJ", "Elizabeth": "NJ"}, BOX, 6)
    assert listings == [] and api.calls == ["Newark"]
    assert len(gaps) == 1 and "not searched: Newark, Elizabeth" in gaps[0] and words in gaps[0]


def test_one_city_failing_is_a_gap_and_the_rest_still_load(clock):
    item = listing(1, "Elizabeth")
    api = FakeRentCast({"Elizabeth": [item]}, {item["formattedAddress"]: record()}, {"Newark": 500})
    listings, gaps = rentcast.collect(client(api, clock), {"Newark": "NJ", "Elizabeth": "NJ"}, BOX, 6)
    assert len(listings) == 1
    assert gaps == ["not searched: Newark (RentCast answered 500)"]
    assert api.calls.count("Newark") == 1       # no retry


def test_running_out_halfway_names_the_cities_that_were_not_searched(clock):
    api = FakeRentCast()
    _, gaps = rentcast.collect(client(api, clock, limit=1), {"Newark": "NJ", "Elizabeth": "NJ"}, BOX, 6)
    assert gaps == ["not searched: Elizabeth (the limit of 1 requests in 31 days is used up)"]


def test_price_screen_comes_first_then_cheapest_per_bedroom(clock):
    items = [listing(1, price=900_000), listing(2, price=600_000), listing(3, price=2_500_000),
             listing(4, price=550_000, bedrooms=None), listing(5, price=800_000)]
    records = {item["formattedAddress"]: record() for item in items}
    api = FakeRentCast({"Newark": items}, records)
    listings, gaps = rentcast.collect(client(api, clock), {"Newark": "NJ"}, BOX, 2)
    assert api.calls[1:] == [items[1]["formattedAddress"], items[4]["formattedAddress"]]
    assert [x.price for x in listings] == [600_000, 800_000]
    assert gaps == ["listings not looked up yet: 2 (2 lookups per run)"]


def test_missing_facts_are_counted_not_hidden(clock):
    items = [listing(1), listing(2), listing(3), listing(4, price=None)]
    records = {items[0]["formattedAddress"]: record(), items[1]["formattedAddress"]: {"features": None}}
    _, gaps = rentcast.collect(client(FakeRentCast({"Newark": items}, records), clock), {"Newark": "NJ"}, BOX, 6)
    assert gaps == ["listings without a price or an address: 1", "listings with no unit count at RentCast: 2"]


def test_a_full_page_may_be_cut_off(clock):
    items = [listing(n) for n in range(rentcast.PAGE_SIZE)]
    _, gaps = rentcast.collect(client(FakeRentCast({"Newark": items}), clock), {"Newark": "NJ"}, BOX, 0)
    assert "some may be missing" in gaps[0]


def test_units_latest_tax_and_city_are_read_right():
    taxes = {"2025": {"year": 2025, "total": 12_340}, "2023": {"year": 2023, "total": 99_000}, "2026": {"year": 2026}}
    found = rentcast.to_listing(listing(1, bedrooms=None), record(4, bedrooms=8, propertyTaxes=taxes), "Newark")
    assert (found.units, found.beds, found.annual_tax) == (4, 8, 12_340)
    assert (found.city, found.listed_on) == ("Newark", "2026-12-20")      # the API said NEWARK
    assert rentcast.latest_tax({}) is None


def test_an_unknown_city_or_a_missing_key_is_explained_before_any_request(tmp_path, monkeypatch):
    api, config = FakeRentCast(), settings.read(settings.CONFIGS / "homes" / "buy_box.yml")
    path = tmp_path / "box.yml"
    settings.write(path, {**config, "cities": ["Newark", "Atlantis"]})
    with pytest.raises(settings.SetupError, match="Atlantis.*Known towns.*homes_markets.csv"):
        flow.run(tmp_path, path, session=api)
    monkeypatch.delenv("RENTCAST_API_KEY")
    with pytest.raises(settings.SetupError, match="RENTCAST_API_KEY is missing"):
        flow.run(tmp_path, session=api)
    assert api.calls == []


# Mortgage rates

class FakeFred:
    def __init__(self, week=None, rate=7.0):
        self.week, self.rate, self.calls = week, rate, 0

    def text(self, url):
        self.calls += 1
        if not self.week:
            raise SourceRefused("403 from FRED")
        return f"observation_date,{url.split('=')[-1]}\n{self.week},{self.rate}\n"


def store_rate(week, origin):
    with warehouse.connect() as con:
        warehouse.replace_rows(con, "raw.mortgage_rates", flow.rates.RAW_SCHEMA, [
            {"series": series, "week_ending": week, "rate_pct": 6.5, "loaded_from": origin}
            for series in ("MORTGAGE30US", "MORTGAGE15US")], keys=["series", "week_ending"])


def rates_ctx(tmp_path, clock, fred):
    return {"sample": False, "output": tmp_path, "gaps": [], "rates_client": fred, "now": clock}


def test_a_recent_real_rate_is_reused_and_an_old_one_is_a_gap_when_fred_fails(tmp_path, clock):
    fred = FakeFred()
    store_rate(date(2026, 12, 26), "fred")       # 9 days old
    ctx = rates_ctx(tmp_path, clock, fred)
    flow.refresh_rates(ctx)
    assert (fred.calls, ctx["gaps"]) == (0, [])
    clock.forward(days=1)
    flow.refresh_rates(ctx)
    assert fred.calls == 1
    assert ctx["gaps"] == ["mortgage rate is from 2026-12-26, FRED could not be read (SourceRefused)"]


def test_a_real_run_never_falls_back_to_sample_rates(tmp_path, clock):
    store_rate(date(2027, 1, 1), "sample")
    with pytest.raises(settings.SetupError, match="No mortgage rates stored yet"):
        flow.refresh_rates(rates_ctx(tmp_path, clock, FakeFred()))


# The whole pipeline

def test_two_weekly_runs_show_the_price_cut_and_the_gaps(tmp_path, clock, monkeypatch):
    monkeypatch.setenv("DBT_TARGET_PATH", str(tmp_path / "target"))
    monkeypatch.setenv("DBT_LOG_PATH", str(tmp_path / "logs"))
    config = settings.read(settings.CONFIGS / "homes" / "buy_box.yml")
    config["assumptions"]["target_cap_rate"] = 0.065       # the dbt unit tests must still pass
    settings.write(tmp_path / "box.yml", config)
    # Jersey City controls rents from 5 units up, so on the numbers a 3-unit building can rate "Pursue".
    # RentCast sends no rent, so the rent is a guess and the verdict stops at "Low offer".
    cheap, dear = listing(1, "Jersey City", price=560_000, bedrooms=9), listing(2, "Elizabeth", price=1_900_000)
    api = FakeRentCast({"Jersey City": [cheap], "Elizabeth": [dear]},
                       {cheap["formattedAddress"]: record(3), dear["formattedAddress"]: record(3)},
                       {"East Orange": 500})
    store_rate(date(2026, 12, 31), "sample")               # left over from a demo, must be replaced
    fred = FakeFred("2026-12-31")

    def run():
        return flow.run(tmp_path, tmp_path / "box.yml", session=api, rates_client=fred, now=clock)

    first = run()
    assert first["sample"] is False and api.calls.count("Newark") == 1
    with warehouse.connect() as con:
        assert con.execute("select distinct loaded_from from rates_weekly").fetchall() == [("fred",)]
    assert first["message"].headline == "Nothing worth full price"
    top = first["message"].sections[0].cards[0]
    assert (top.title, top.tag, top.figures[0]) == ("1. 1 Example Ave, Jersey City", "Low offer", ("Asking", "$560,000"))

    clock.forward(days=7)
    cheap["price"] = 532_000
    page = Path(run()["report"]).read_text()
    assert "$560,000" in page and "$532,000" in page and "-5.0%" in page
    assert "not searched: East Orange (RentCast answered 500)" in page
    assert "Sample data" not in page and "(sample rates)" not in page
    assert api.calls.count(cheap["formattedAddress"]) == 1     # the property record was kept
