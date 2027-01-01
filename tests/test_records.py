"""Public records: read from made-up answers, never from a real office."""
import json
from datetime import date, datetime

import pytest

from scout.core import settings, warehouse
from scout.homes import decisions, flow, records


class Office:
    """Answers each request with the first entry whose key is in the address asked."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def text(self, url):
        self.asked.append(url)
        return json.dumps(next(answer for key, answer in self.answers.items() if key in url))


def nj(**lot):
    lot = {"PROP_LOC": "12 MAIN ST", "BLDG_DESC": "3F-6U", "DWELL": 2, "LAST_YR_TX": 9000, "DEED_DATE": "220110",
           "SALE_PRICE": 575000, **lot}
    return Office({"maps.nj.gov": {"features": [{"attributes": lot}]}})


def test_new_jersey_units_tax_and_last_sale():
    found = records.new_jersey(nj(), "12 Main Street", 40.7, -74.1)
    assert (found["legal_units"], found["units_are_certain"], found["annual_tax"]) == (6, True, 9000)
    assert (found["bought_on"], found["bought_price"]) == ("2022-01-10", 575000)


@pytest.mark.parametrize("text, units", [("3F-6U/2F-2U-H", 8), ("4 FAM", 4), ("2-FAM DWLG", 2), ("12 APTS", 12), ("3SBCL", None)])
def test_units_from_the_tax_list_description(text, units):
    assert records.units_from_description(text) == units


def test_a_guess_from_the_dwelling_count_is_marked_uncertain():
    found = records.new_jersey(nj(BLDG_DESC="3SBCL", DWELL=4), "12 Main St", 40.7, -74.1)
    assert (found["legal_units"], found["units_are_certain"]) == (4, False)


def test_the_lot_next_door_is_not_this_building():
    assert records.new_jersey(nj(PROP_LOC="14 MAIN ST"), "12 Main St", 40.7, -74.1) is None
    assert records.same_building("12-14 Main St", "14 MAIN STREET")


def test_a_one_dollar_deed_is_not_a_price_and_a_bad_date_is_blank():
    found = records.new_jersey(nj(SALE_PRICE=1, DEED_DATE="999999"), "12 Main St", 40.7, -74.1)
    assert (found["bought_price"], found["bought_on"]) == (None, None)


def test_an_error_answer_is_not_read_as_nothing_found():
    with pytest.raises(ValueError, match="error"):
        records.new_jersey(Office({"maps.nj.gov": {"error": {"code": 500}}}), "12 Main St", 40.7, -74.1)


def test_new_york_city_violations_and_deed():
    office = Office({
        "64uk-42ks": [{"borocode": "3", "block": "0001", "lot": "0002", "address": "12 MAIN STREET", "unitsres": "4"}],
        "wvxf-dwi5": [{"class": "C", "n": "2"}, {"class": "A", "n": "1"}],
        "8h5j-fqxa": [{"document_id": "D1"}],
        "bnx9-e6tj": [{"document_date": "2019-03-01T00:00:00", "document_amt": "800000"}]})
    found = records.new_york_city(office, "12 Main St", 40.7, -73.9)
    assert (found["legal_units"], found["violations"], found["violations_hazardous"]) == (4, 3, 2)
    assert (found["bought_on"], found["bought_price"]) == ("2019-03-01", 800000.0)
    assert not any("ownername" in url or "party" in url for url in office.asked)       # owners are never asked for


def test_the_run_looks_a_building_up_once_and_reprices_it(tmp_path, monkeypatch):
    monkeypatch.setenv("DBT_TARGET_PATH", str(tmp_path / "target"))
    monkeypatch.setenv("DBT_LOG_PATH", str(tmp_path / "logs"))
    day = tmp_path / "in" / "2026-12-30"
    day.mkdir(parents=True)
    (day / "listings.csv").write_text("address,city,units,price,market_rent,latitude,longitude\n"
                                      "12 Main St,Elizabeth,3,600000,7500,40.6,-74.2\n")
    office = nj(BLDG_DESC="2 FAM")
    fred = type("Fred", (), {"text": lambda self, url: f"observation_date,{url.split('=')[-1]}\n2026-12-31,6.0\n"})()

    def run(now):
        return flow.run(tmp_path / "out", input_dir=tmp_path / "in", records_client=office, rates_client=fred,
                        now=lambda: now)

    run(datetime(2026, 12, 31).astimezone())
    with warehouse.connect() as con:
        assert con.execute("select status from homes_checks where check_name = 'Legal units'").fetchone() == ("fail",)
        assert con.execute("select tax_used, verdict from homes_deals").fetchone()[0] == 9000
    asked = len(office.asked)
    run(datetime(2027, 1, 2).astimezone())                       # checked 2 days ago, so not again
    assert len(office.asked) == asked == 1
    with warehouse.connect() as con:
        assert con.execute("select checked_on from raw.public_records").fetchall() == [(date(2026, 12, 31),)]


def test_a_person_wins_over_a_program_and_a_typo_stops_the_run(tmp_path):
    (tmp_path / "findings.csv").write_text("address,city,check,status,note\n1 A St,Newark,Condition,fail,from the photos\n")
    (tmp_path / "checked.csv").write_text("address,city,check,status,note\n1 A St,Newark,Condition,pass,saw it myself\n")
    (tmp_path / "decisions.csv").write_text("address,city,decision,note,decided_on\n1 A St,Newark,maybe,,\n")
    ctx = {"hand_checked": tmp_path / "checked.csv"}
    with pytest.raises(settings.SetupError, match="decisions.csv line 2"):
        flow.hand_checks(ctx)
    (tmp_path / "decisions.csv").unlink()
    decisions.save(tmp_path / "decisions.csv", "1 A Street", "Newark", "watch", "ask again", "2026-12-31")
    decisions.save(tmp_path / "decisions.csv", "1 A St", "Newark", "tour", "", "2027-01-02")    # same building
    assert [row["decision"] for row in decisions.read(tmp_path / "decisions.csv")] == ["tour"]
