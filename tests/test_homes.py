import pytest

from scout.core.settings import SetupError
from scout.homes import flow, story
from scout.homes.listing import Listing, property_key, to_number
from scout.homes.sources import FILE_PATTERN, SOURCES

DAY = flow.SAMPLE_DIR / "2026-12-28"


@pytest.mark.parametrize("name", ["redfin", "loopnet", "crexi"])       # "my list" has its own test
def test_every_source_returns_the_same_shape(name):
    listings = SOURCES[name]((DAY / FILE_PATTERN[name]).read_text())
    assert listings
    for listing in listings:
        assert listing.source == name
        assert listing.units > 0 and listing.price > 0 and listing.city


def test_listings_without_units_or_price_are_left_out():
    html = ('<article data-id="1"><p data-field="price">Price undisclosed</p>'
            '<p data-field="units">4 Units</p></article>')
    assert SOURCES["loopnet"](html) == []


def test_same_building_gets_the_same_key_on_every_site():
    assert property_key("12 EXAMPLE AVENUE", "Newark") == property_key("12 Example Ave.", "newark")
    assert property_key("12 Example Ave", "Newark") != property_key("14 Example Ave", "Newark")


@pytest.mark.parametrize("text, number", [("$899,000", 899000), ("3 Units", 3), ("", None), ("n/a", None)])
def test_to_number(text, number):
    assert to_number(text) == number


def test_one_broken_site_does_not_stop_the_others(tmp_path):
    day = tmp_path / "2026-12-28"
    day.mkdir()
    for name, filename in FILE_PATTERN.items():
        if name != "my list":
            (day / filename).write_text("{broken" if name == "crexi" else (DAY / filename).read_text())
    box = {"min_units": 2, "max_units": 8, "min_price": 0, "max_price": 9_000_000}
    ctx = {"input": tmp_path, "box": box, "gaps": []}
    flow.collect_files(ctx)
    assert {row["source"] for row in ctx["rows"]} == {"redfin", "loopnet"}
    assert ctx["gaps"] == ["2026-12-28 crexi: JSONDecodeError"]


def test_a_missing_folder_is_explained(tmp_path):
    with pytest.raises(SetupError, match="Folder not found"):
        flow.run(tmp_path, input_dir=tmp_path / "nowhere")


def test_a_misspelled_assumption_is_not_ignored():
    with pytest.raises(SetupError, match="target_cap_rat"):
        flow.check_assumptions({"target_cap_rat": 0.08})


def deal(**changes):
    """One row of homes_deals, with what story.py reads."""
    return {"address": "1 Example Ave", "city": "Newark", "units": 3, "asking_price": 700_000, "max_offer": 600_000,
            "cash_flow_at_ask": -200, "cash_flow_at_max": 400, "yearly_return_at_ask": 0.04,
            "yearly_return_at_ask_if_flat": 0.01, "yearly_return_at_max": 0.1, "yearly_return_at_max_if_flat": 0.05,
            "index_return": 0.08, "price_cut_pct": 0, "days_listed": 10, "rent_is_assumed": False,
            "is_rent_controlled": False, "rent_resets_when_empty": False, "market_rent": 6000, "current_rent": 6000, "landlord_pays_heat": True,
            "counts_on_upside": False, "seller_waiting_days": 90, "renovation": 45_000, "annual_tax": 12_000, "tax_used": 12_000,
            "tax_is_estimated": False, "max_as_it_is": 600_000, "max_if_renovated": None, **changes}


def test_the_story_follows_the_numbers():
    against = " ".join(story.speaks_against(deal(annual_tax=1_000, tax_is_estimated=True)))
    assert "loses about $200 a month" in against and "4.0% a year against 8.0%" in against
    assert "$1,000 looks partial: we used $12,000" in against
    good = deal(cash_flow_at_ask=300, yearly_return_at_ask=0.12, yearly_return_at_ask_if_flat=0.09)
    assert "$300 a month" in story.speaks_for(good)[0] and story.speaks_against(good) == []


def test_the_draft_asks_three_things_and_names_nobody():
    text = story.draft(deal(is_rent_controlled=True))
    assert text.count("- ") == 3 and "1 Example Ave, Newark" in text


def test_hand_checks_match_the_building_however_the_address_is_written(tmp_path):
    file = tmp_path / "checked.csv"
    file.write_text("address,city,check,status,note\n12 EXAMPLE AVENUE,Newark,Street View,fail,Boarded up next door\n")
    assert flow.read_hand_checks(file) == [
        {"line": 2, "property_key": "12-example-ave-newark", "check_name": "Street View", "status": "fail",
         "note": "Boarded up next door"}]
    assert flow.read_hand_checks(tmp_path / "missing.csv") == []


@pytest.mark.parametrize("line", ["1 A St,Newark,Streetview,pass,", "1 A St,Newark,Condition,good,", "1 A St,Newark,Rent control,pass,"])
def test_a_typo_in_a_hand_check_stops_the_run(tmp_path, line):
    file = tmp_path / "checked.csv"
    file.write_text(f"address,city,check,status,note\n{line}\n")
    with pytest.raises(SetupError, match=r"checked.csv line 2"):
        flow.read_hand_checks(file)


def test_redfin_link_is_kept_only_when_it_is_a_web_address():
    header = "ADDRESS,CITY,PRICE,BEDS,MLS#,UNITS,URL (SEE https://example.com FOR INFO)\n"
    rows = "1 A St,Newark,500000,4,1,2,https://example.com/1\n2 A St,Newark,500000,4,2,2,javascript:x\n"
    assert [x.link for x in SOURCES["redfin"](header + rows)] == ["https://example.com/1", None]


def test_your_own_list_reads_blanks_and_keeps_only_web_links():
    header = ("address,city,units,price,beds,link,market_rent,sold_price_nearby,latitude,longitude,landlord_heat\n")
    rows = ('1 A St,Newark,3,500000,6,https://example.com/1,6000,450000,40.7,-74.1,no\n'
            '2 A St,Newark,2,400000,,javascript:x,,,,,\n'
            '3 A St,Newark,,400000,,,,,,,\n')
    first, second = SOURCES["my list"](header + rows)            # the third has no unit count
    assert (first.market_rent, first.sold_price_nearby, first.longitude, first.landlord_heat) == (6000, 450000, -74.1, False)
    assert first.link == "https://example.com/1" and (second.link, second.beds, second.latitude) == (None, None, None)
    assert second.landlord_heat is True


def test_a_source_you_never_use_is_not_a_gap_but_a_missing_day_is(tmp_path):
    for day, names in (("2026-12-29", ["listings.csv", "redfin.csv"]), ("2026-12-30", ["listings.csv"])):
        (tmp_path / day).mkdir()
        for name in names:
            (tmp_path / day / name).write_text("address,city,units,price\n1 A St,Newark,3,600000\n" if name == "listings.csv"
                                               else "ADDRESS,CITY,PRICE,BEDS,MLS#,UNITS\n")
    ctx = {"input": tmp_path, "box": {"min_units": 2, "max_units": 8, "min_price": 1, "max_price": 10**7}, "gaps": []}
    flow.collect_files(ctx)
    assert ctx["gaps"] == ["2026-12-30 redfin: FileNotFoundError"]


def test_a_town_without_rents_is_named(tmp_path):
    (tmp_path / "2026-12-30").mkdir()
    (tmp_path / "2026-12-30" / "listings.csv").write_text(
        "address,city,units,price\n1 A St,Newark,3,600000\n2 A St,Nowhere,3,600000\n")
    ctx = {"input": tmp_path, "box": {"min_units": 2, "max_units": 8, "min_price": 1, "max_price": 10**7}, "gaps": []}
    flow.collect_files(ctx)
    assert ctx["gaps"] == ["no rent assumptions, so left out: Nowhere (1)"]
    assert [row["city"] for row in ctx["rows"]] == ["Newark"]


def test_a_far_town_asks_for_a_bigger_building():
    box = {"min_units": 2, "max_units": 8, "min_price": 500000, "max_price": 2000000,
           "min_units_far": 4, "min_price_far": 800000}
    small = Listing(source="x", source_id="1", address="1 A St", city="Bridgeport", units=3, price=700000, beds=None)
    assert flow.in_buy_box(small, box) and not flow.in_buy_box(small, box, far=True)
    assert "Bridgeport" in flow.far_towns(40) and "Newark" not in flow.far_towns(40)


def test_renovating_is_offered_only_when_it_is_worth_more():
    def plans(**changes):
        return [plan for plan, _, _ in story.options(deal(**changes))]

    assert "Renovate and raise rents" in plans(max_if_renovated=650_000)
    assert "Renovate and raise rents" not in plans(max_if_renovated=600_000)
    assert "Renovate and raise rents" not in plans(max_if_renovated=650_000, renovation=0)


def test_upside_on_an_assumed_rent_is_said_plainly():
    assert story.upside_warning(deal(rent_is_assumed=True, counts_on_upside=True)) == "Upside rests on an assumed rent"
    assert story.upside_warning(deal(rent_is_assumed=False, counts_on_upside=True)) is None
    assert story.upside_warning(deal(rent_is_assumed=True, counts_on_upside=False)) is None


def test_a_posted_rent_far_above_market_asks_for_the_rent_roll():
    high = deal(current_rent=8000, market_rent=6000)
    assert "33% above our market estimate: ask for the rent roll" in story.speaks_against(high)[0]
    assert "rent roll" in story.questions(high)[0]
    assert not story.rent_looks_high(deal(current_rent=6500))
    assert not story.rent_looks_high(deal(current_rent=8000, rent_is_assumed=True))
