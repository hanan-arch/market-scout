import csv
import html
import io
import json
import re
import shutil
import subprocess

import pytest
import yaml

from scout.core import settings
from scout.homes import own_rents
from scout.homes.listing import property_key
from scout.web.app import create_app

HERE = {"Origin": "http://localhost"}


@pytest.fixture
def configs(tmp_path):
    return shutil.copytree(settings.CONFIGS, tmp_path / "configs")


@pytest.fixture
def web(tmp_path, configs):
    return create_app(tmp_path / "output", configs).test_client()


def filled_in(web, address):
    """The form as the browser would send it if nothing was changed."""
    page = web.get(address).text
    form = {name: html.unescape(value) for name, value in re.findall(r'<input[^>]* name="(.*?)" value="(.*?)"', page)}
    for name, options in re.findall(r'<select[^>]* name="(.*?)">(.*?)</select>', page, re.S):
        form[name] = re.search(r'value="(\w+)" selected', options)[1]
    return form


def test_saving_without_changes_keeps_every_setting(web, configs):
    for path in configs.glob("*/*.yml"):
        before = yaml.safe_load(path.read_text())
        address = f"/settings/{path.parent.name}/{path.stem}"
        reply = web.post(address, data=filled_in(web, address), headers=HERE)
        assert reply.status_code == 302, path
        after = yaml.safe_load(path.read_text())
        assert {key: after[key] for key in before} == before


def test_changing_the_car_is_saved(web, configs):
    path = configs / "cars" / "gle_350.yml"
    web.post("/settings/cars/gle_350", data={**filled_in(web, "/settings/cars/gle_350"), "make": "Audi", "model": "Q7", "regions": "NJ, NY"},
             headers=HERE)
    saved = settings.read(path)
    assert (saved["name"], saved["regions"]) == ("Audi Q7", ["NJ", "NY"])


@pytest.mark.parametrize("change, message", [
    ({"buy_box.min_units": "many"}, "Use a number"),
    ({"buy_box.min_units": "99"}, "Use a number from 2 to 8"),
    ({"buy_box.min_price": "3,000,000"}, "Lowest price is larger"),
    ({"cities": ""}, "cannot be blank")])
def test_a_bad_value_is_explained_and_nothing_is_saved(web, configs, change, message, monkeypatch):
    monkeypatch.setenv("RENTCAST_API_KEY", "key")
    path = configs / "homes" / "buy_box.yml"
    before = path.read_text()
    reply = web.post("/settings/homes/buy_box", data={**filled_in(web, "/settings/homes/buy_box"), **change}, headers=HERE)
    assert reply.status_code == 422 and message in reply.text
    assert path.read_text() == before


def test_add_a_car(web, configs):
    reply = web.post("/cars/new", data={"make": "../Lexus", "model": "RX 350"}, headers=HERE)
    assert reply.location == "/settings/cars/lexus_rx_350"
    assert (configs / "cars" / "lexus_rx_350.yml").exists()


def test_other_sites_and_other_computers_are_refused(web):
    assert web.post("/cars/new", data={"make": "A", "model": "B"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert web.post("/cars/new", data={"make": "A", "model": "B"}).status_code == 403
    assert web.get("/", headers={"Host": "evil.example"}).status_code == 403


def test_unknown_files_are_not_opened(web):
    assert web.get("/settings/cars/..%2f..%2fREADME").status_code == 404
    assert web.get("/reports/sample/demo.duckdb").status_code == 404


def test_a_failed_run_shows_the_reason(web, monkeypatch):
    def failed(command, **_):
        return subprocess.CompletedProcess(command, 1, "", "log line\n\nRENTCAST_API_KEY is missing.")
    monkeypatch.setattr(subprocess, "run", failed)
    reply = web.post("/run/homes/buy_box", data={"data": "real"}, headers=HERE, follow_redirects=True)
    assert "RENTCAST_API_KEY is missing." in reply.text


def test_no_page_shows_a_key(configs, tmp_path, monkeypatch):
    monkeypatch.setenv("RENTCAST_API_KEY", "secret-value")
    page = create_app(tmp_path / "output", configs, inbox=tmp_path / "inbox" / "homes").test_client().get("/homes").text
    assert "secret-value" not in page and "Update now" in page
    assert "_API_KEY" not in page and "SCOUT_" not in page


def test_a_decision_is_saved_from_the_page_and_other_sites_cannot(tmp_path):
    output, decided = tmp_path / "out", tmp_path / "decisions.csv"
    output.mkdir()
    (output / "homes_top.json").write_text('[{"address": "1 A St", "city": "Newark", "verdict": "Pursue", "decision": null}]')
    client = create_app(output, decided_file=decided).test_client()
    assert "1 A St, Newark" in client.get("/decisions").get_data(as_text=True)
    form = {"address": "1 A St", "city": "Newark", "decision": "pass", "note": "too far"}
    assert client.post("/decisions", data=form, headers={"Origin": "http://elsewhere.test"}).status_code == 403
    here = {"Origin": "http://localhost"}
    assert client.post("/decisions", data={**form, "decision": "maybe"}, headers=here).status_code == 400
    assert client.post("/decisions", data=form, headers=here).status_code == 302
    assert "pass: too far" in client.get("/decisions").get_data(as_text=True)


def test_saved_listings_can_run_without_a_key(tmp_path, monkeypatch):
    monkeypatch.delenv("RENTCAST_API_KEY", raising=False)
    inbox = tmp_path / "inbox"
    client = create_app(tmp_path / "output", inbox=inbox).test_client()
    assert "Run saved listings" not in client.get("/settings/homes/buy_box").text
    assert client.post("/run/homes/buy_box", data={"data": "saved"}, headers=HERE).status_code == 400

    (inbox / "2026-12-30").mkdir(parents=True)
    assert "Run saved listings" in client.get("/settings/homes/buy_box").text
    ran = []

    def fake(command, **_):
        ran.extend(command)
        return subprocess.CompletedProcess(command, 1, "", "stopped here")
    monkeypatch.setattr(subprocess, "run", fake)
    client.post("/run/homes/buy_box", data={"data": "saved"}, headers=HERE)
    assert ran[-2:] == ["--input", str(inbox.resolve())] and "--sample" not in ran


def test_a_report_that_was_never_made_says_so(web):
    reply = web.get("/reports/rates.html")
    assert reply.status_code == 404 and "No report here yet" in reply.text


def test_each_tool_shows_its_report_under_one_menu(tmp_path):
    (tmp_path / "sample").mkdir(parents=True)
    (tmp_path / "sample" / "rates.html").write_text("<header>own menu</header><main><h1>Sample rate</h1></main>")
    client = create_app(tmp_path).test_client()
    page = client.get("/rates").text
    assert "Sample rate" in page and "Everything below is invented" in page and "own menu" not in page
    for address in ("/homes", "/cars", "/decisions", "/settings"):
        assert 'href="/rates"' in client.get(address).text
    assert "No real report yet" in client.get("/rates?data=real").text
    assert "Sample rate" in client.get("/rates?data=../x").text
    assert client.get("/rates", headers={"Host": "evil.example"}).status_code == 403


def test_a_run_ends_on_the_tool_page(web, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, "", ""))
    reply = web.post("/run/rates/rates", data={"data": "sample"}, headers=HERE)
    assert reply.location == "/rates?data=sample"


def test_a_private_lease_feed_can_run_and_no_page_names_a_variable(tmp_path, monkeypatch):
    for name in ("RENTCAST_API_KEY", "SCOUT_CARS_FEED"):
        monkeypatch.delenv(name, raising=False)
    client = create_app(tmp_path / "output", inbox=tmp_path / "inbox" / "homes").test_client()
    for address in ("/cars", "/settings/cars", "/homes", "/settings/homes/buy_box"):
        page = client.get(address).text
        assert "RENTCAST" not in page and "SCOUT_" not in page and "How to connect one" in page
    assert client.get("/help/cars").status_code == 200
    assert client.post("/run/cars/gle_350", data={"data": "saved"}, headers=HERE).status_code == 400

    feed = tmp_path / "inbox" / "cars" / "lease_feed.json"
    feed.parent.mkdir(parents=True)
    feed.write_text("{}")
    assert "Update now" in client.get("/cars").text
    ran = []

    def fake(command, **_):
        ran.extend(command)
        return subprocess.CompletedProcess(command, 1, "", "stopped here")
    monkeypatch.setattr(subprocess, "run", fake)
    client.post("/run/cars/gle_350", data={"data": "saved"}, headers=HERE)
    assert ran[-2:] == ["--feed", str(feed.resolve())]


def test_your_rent_for_a_building_is_saved_and_can_be_removed(tmp_path):
    client = create_app(tmp_path / "out", decided_file=tmp_path / "decisions.csv").test_client()
    form = {"address": "12 Example Ave", "city": "Newark", "decision": "", "rent": "7,500"}
    assert client.post("/decisions", data=form, headers={"Origin": "http://localhost"}).status_code == 302
    assert own_rents.read(tmp_path / "rents.csv")["12-example-ave-newark"][2] == 7500
    client.post("/decisions", data={**form, "rent": ""}, headers={"Origin": "http://localhost"})
    assert own_rents.read(tmp_path / "rents.csv") == {}


def building(address, **changes):
    return {"address": address, "city": "Newark", "units": 3, "asking": 700_000, "max_offer": 600_000,
            "below_asking": 0.1429, "verdict": "Low offer", "cash_on_cash": 0.07, "cash_flow": -120,
            "checks_passed": 10, "days_listed": 12, "rent_assumed": True, "rent_controlled": False, "warning": None,
            "minutes": 25, "link": "https://example.com/1", **changes}


@pytest.fixture
def table(tmp_path):
    output, decided = tmp_path / "out", tmp_path / "decisions.csv"
    output.mkdir()
    rows = [building("1 A St"), building("=HYPERLINK(1) Rd", max_offer=None, cash_flow=None, verdict="Pass", link=None)]
    (output / "homes_all.json").write_text(json.dumps(rows))
    decided.write_text("address,city,decision,note,decided_on\n1 A Street,Newark,watch,ask about the roof,2026-01-01\n")
    return create_app(output, decided_file=decided).test_client(), decided


def test_all_buildings_are_listed_with_decisions_and_towns(table):
    client, _ = table
    page = client.get("/buildings").text
    assert "1 A St" in page and "ask about" not in page
    assert "<option selected>watch</option>" in page
    assert '<option value="Newark">Newark (' in page and 'target="_blank" rel="noopener noreferrer"' in page


def test_no_run_yet_is_explained(web):
    assert "No buildings yet" in web.get("/buildings").text


def test_a_decision_from_the_table_keeps_the_note_and_other_sites_cannot(table):
    client, decided = table
    form = {"address": "1 A St", "city": "Newark", "decision": "tour"}
    assert client.post("/buildings/decision", data=form, headers={"Origin": "http://elsewhere.test"}).status_code == 403
    assert client.post("/buildings/decision", data={**form, "decision": "maybe"}, headers=HERE).status_code == 400
    assert client.post("/buildings/decision", data=form, headers=HERE).status_code == 204
    assert "1 A St,Newark,tour,ask about the roof" in decided.read_text()


def test_the_download_has_the_shown_rows_in_order_and_no_formulas(table):
    client, _ = table
    keys = [property_key("=HYPERLINK(1) Rd", "Newark"), property_key("1 A St", "Newark"), "nope"]
    reply = client.post("/buildings/csv", data={"data": "real", "keys": " ".join(keys)}, headers=HERE)
    assert reply.mimetype == "text/csv" and "attachment" in reply.headers["Content-Disposition"]
    first, second = list(csv.DictReader(io.StringIO(reply.text)))
    assert first["Address"] == "'=HYPERLINK(1) Rd" and first["Our max"] == ""
    assert (second["Address"], second["Cash flow a month"], second["Decision"]) == ("1 A St", "-120", "watch")
    assert second["Below asking %"] == "14.3"


def test_each_group_has_its_own_settings(web):
    assert web.get("/settings/homes").location == "/settings/homes/buy_box"
    cars = web.get("/settings/cars").text
    assert "Mercedes GLE 350" in cars and "Weekly report" not in cars
    assert "Your loan" in web.get("/settings/rates").text


def test_listing_service_settings_show_only_with_its_key(web, monkeypatch):
    monkeypatch.delenv("RENTCAST_API_KEY", raising=False)
    assert "Listing requests" not in web.get("/settings/homes/buy_box").text
    monkeypatch.setenv("RENTCAST_API_KEY", "key")
    assert "Listing requests" in web.get("/settings/homes/buy_box").text


def test_how_it_works_and_a_call_with_rent_from_the_deal(tmp_path):
    decided = tmp_path / "decisions.csv"
    client = create_app(tmp_path / "out", decided_file=decided).test_client()
    assert "of asking or more" in client.get("/how").text
    form = {"address": "1 A St", "city": "Newark", "decision": "pass", "note": "too far", "rent": "7,500"}
    assert client.post("/buildings/decision", data=form, headers=HERE).status_code == 204
    assert "too far" in decided.read_text() and "7500" in (tmp_path / "rents.csv").read_text()
    assert client.post("/buildings/decision", data={**form, "rent": "lots"}, headers=HERE).status_code == 400
