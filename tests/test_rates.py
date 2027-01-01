import logging
from datetime import UTC, date, datetime, timedelta

import pytest

from scout.__main__ import parser
from scout.core import notify, warehouse
from scout.core.http import SourceRefused
from scout.core.settings import SetupError
from scout.rates import flow, fred, loan, report
from scout.web.app import create_app

HEAD = "observation_date,MORTGAGE30US\n"


class FredStandIn:
    """Serves made-up CSV. The mortgage series share their lines. No internet."""
    def __init__(self, lines="2026-01-01,6.5\n", treasury=None, lending="2025-10-01,-4.0\n2026-01-01,12.5\n", broken=()):
        self.lines, self.urls, self.broken = lines, [], broken
        self.by_series = {"DGS10": treasury or lines, "SUBLPDRCSM": lending}

    def text(self, url):
        self.urls.append(url)
        series = url.split("id=")[1]
        if series in self.broken:
            raise SourceRefused(f"403 from {url}")
        # market and housing numbers get a believable value on the newest day the mortgage series has
        if series in fred.INDICATORS:
            low, high = fred.INDICATORS[series][2]
            day = self.lines.strip().splitlines()[-1].split(",")[0]
            return f"observation_date,{series}\n{day},{(low + high) / 2}\n"
        return f"observation_date,{series}\n{self.by_series.get(series, self.lines)}"


# --- extract -------------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def no_private_loan(tmp_path, monkeypatch):
    monkeypatch.setattr(loan, "FILE", tmp_path / "no-loan.yml")


def test_fred_missing_week_is_skipped_and_bad_rate_is_refused():
    assert len(fred.parse(HEAD + "2026-01-01,6.5\n2026-01-08,.\n", "MORTGAGE30US")) == 1
    with pytest.raises(ValueError):
        fred.parse(HEAD + "2026-01-01,650\n", "MORTGAGE30US")


def test_a_page_that_is_not_the_csv_or_is_empty_is_refused():
    for text in ("<html>Down for maintenance</html>", "", HEAD):
        with pytest.raises(ValueError):
            fred.parse(text, "MORTGAGE30US")


def test_fred_is_the_default_and_sample_never_goes_online():
    web = FredStandIn()
    ctx = {"client": web, "sample": False}
    flow.extract(ctx)
    assert web.urls == [fred.URL.format(series=s) for s in (*fred.SERIES, *fred.CONTEXT)]
    assert {r["loaded_from"] for r in ctx["rows"]} == {"fred"}
    assert parser().parse_args(["rates"]).sample is False

    ctx = {"client": None, "sample": True}      # no client: going online would crash
    flow.extract(ctx)
    assert {r["loaded_from"] for r in ctx["rows"]} == {"sample"}


# --- load ----------------------------------------------------------------------------------------


def rates_ctx(lines, origin):
    return {"rows": [{**r, "loaded_from": origin} for r in fred.parse(HEAD + lines, "MORTGAGE30US")]}


def stored():
    with warehouse.connect() as con:
        return con.execute("select rate_pct, loaded_from from raw.mortgage_rates order by week_ending").fetchall()


def test_reload_updates_instead_of_duplicating_and_real_never_mixes_with_sample():
    flow.load(rates_ctx("2026-01-01,6.5\n2026-01-08,6.6\n", "sample"))
    flow.load(rates_ctx("2026-01-08,6.7\n", "sample"))
    assert stored() == [(6.5, "sample"), (6.7, "sample")]
    flow.load(rates_ctx("2026-01-08,7.0\n", "fred"))
    assert stored() == [(7.0, "fred")]
    flow.load(rates_ctx("2026-01-01,6.5\n", "sample"))
    assert stored() == [(6.5, "sample")]


def test_a_failed_load_keeps_the_rates_we_had():
    flow.load(rates_ctx("2026-01-01,6.5\n", "fred"))
    broken = rates_ctx("2026-01-08,6.6\n", "sample")
    broken["rows"][0]["rate_pct"] = "not a rate"
    with pytest.raises(Exception, match="(?i)convert"):
        flow.load(broken)
    assert stored() == [(6.5, "fred")]


# --- settings ------------------------------------------------------------------------------------


@pytest.mark.parametrize("text, named", [
    ("history_weeks: 52", "loan_amounts"),
    ("loan_amounts: []\nhistory_weeks: 52", "loan_amounts"),
    ("loan_amounts: 300000\nhistory_weeks: 52", "loan_amounts"),
    ("loan_amounts: [300000, -5]\nhistory_weeks: 52", "loan_amounts"),
    ("loan_amounts: [300k]\nhistory_weeks: 52", "loan_amounts"),
    ("loan_amounts: [300000]", "history_weeks"),
    ("loan_amounts: [300000]\nhistory_weeks: 0", "history_weeks"),
    ("loan_amounts: [300000]\nhistory_weeks: 10.5", "history_weeks"),
    ("loan_amounts: [300000]\nhistory_weeks: yes", "history_weeks"),
    ("loan_amounts: [300000]\nhistory_weeks: 52\nrange_years: 0", "range_years"),
    ("just some text", "name: value"),
])
def test_bad_settings_stop_before_anything_runs(tmp_path, text, named):
    path = tmp_path / "rates.yml"
    path.write_text(text)
    web = FredStandIn()
    with pytest.raises(SetupError, match=named):
        flow.run(tmp_path, path, client=web)
    assert web.urls == []


# --- report --------------------------------------------------------------------------------------


def latest(week, **changes):
    return [{"series": "MORTGAGE30US", "week_ending": week, "rate_pct": 6.5,
             "change_1w": None, "change_1y": None, **changes}]


def test_a_feed_is_stale_after_nine_days():
    week = date(2026, 1, 1)
    assert report.stale_note(latest(week), week + timedelta(days=9)) is None
    assert "10 days old" in report.stale_note(latest(week), week + timedelta(days=10))
    one_late = latest(week) + latest(week + timedelta(days=14))
    assert report.stale_note(one_late, week + timedelta(days=14))


def test_a_change_we_cannot_measure_is_left_out():
    week = date(2026, 1, 1)
    assert report.changes(latest(week)[0]) == ""
    assert report.changes(latest(week, change_1y=-0.5)[0]) == "-0.50 in a year"
    assert report.changes(latest(week, change_1w=0.0, change_1y=0.5)[0]) == "no change in a week, +0.50 in a year"


def test_chart_spaces_weeks_by_date_and_handles_a_flat_or_single_week():
    start = date(2026, 1, 1)
    gap = report.chart([(start, 6.0), (start + timedelta(7), 7.0), (start + timedelta(28), 6.5)])
    x = [float(point.split(",")[0]) for point in gap["points"].split()]
    assert x[0] == report.LEFT and x[-1] == report.RIGHT
    assert x[1] - x[0] == pytest.approx((x[2] - x[0]) / 4, abs=0.1)
    assert gap["weeks"] == 5
    assert report.chart([(start, 6.0), (start + timedelta(7), 6.0)])["low"] == 6.0
    assert report.chart([(start, 6.0)])["weeks"] == 1


def test_whole_run_uses_the_settings_and_reports_a_stale_feed(tmp_path, caplog, monkeypatch):
    weeks = [date(2025, 1, 2) + timedelta(weeks=n) for n in range(53)]
    rates = [7.0] + [6.0] * 52                  # a year ago 7%, now 6%
    treasury = "".join(f"{w - timedelta(days=1)},4.0\n" for w in weeks)
    web = FredStandIn("".join(f"{w},{r}\n" for w, r in zip(weeks, rates, strict=True)), treasury)
    config = tmp_path / "rates.yml"
    config.write_text("loan_amounts: [200000]\nhistory_weeks: 10\n")

    with caplog.at_level(logging.WARNING, logger="scout"):
        ctx = flow.run(tmp_path / "out", config, client=web, now=datetime(2026, 2, 1, tzinfo=UTC))

    page = (tmp_path / "out" / "rates.html").read_text(encoding="utf-8")
    assert ctx["report"] == str(tmp_path / "out" / "rates.html")
    assert "last 10 weeks" in page
    assert "$200,000" in page and "$300,000" not in page
    assert "31 days old" in page and "31 days old" in caplog.text
    assert "Freddie Mac" in page and 'href="https://fred.stlouisfed.org/series/MORTGAGE30US"' in page

    message = ctx["message"]
    old, missing, brief, rates_now, dollars, checks = message.sections
    assert message.subject == "Mortgage rates, week ending January 01, 2026"
    assert [(card.title, card.subtitle) for card in rates_now.cards] == [
        ("30-year fixed", "no change in a week, -1.00 in a year"), ("15-year fixed", "no change in a week, -1.00 in a year")]
    assert dollars.rows == [("$200,000 over 30 years", "$1,199 a month, $132 less than a year ago")]
    said = dict(brief.rows)
    assert said["In dollars"] == ("A $200,000 loan costs $1,199 a month, the same as 13 weeks ago and "
                                  "$132 less than 52 weeks ago. Each quarter point adds about $32.")
    assert said["Where it sits"] == "Higher than in 0% of weeks since January 2025 (low 6.00%, high 7.00%)."
    assert said["Why"] == ("In 13 weeks the rate moved no change: no change from the 10-year Treasury, no change from "
                           "the spread. The spread over the 10-year Treasury is 2.00 points (average since 2025: 2.02).")
    assert said["Apartment loans"].startswith("Fed survey, January 2026: on balance 12.5% of banks tightened")
    assert [gap for gap, _ in missing.rows] == [
        "10-year Treasury: the newest yield is from December 31, 2025."]
    assert "31 days old" in old.rows[0][0] and "Freddie Mac" in message.footer
    assert [name for name, _ in checks.rows] == [
        "Fresh: watch", "Same week: pass", "No missing weeks: pass", "Normal move: pass", "All sources: watch"]

    sent = []
    monkeypatch.setattr(notify, "CHANNELS", {"slack": lambda *args: sent.append(args)})
    notify.send("slack", ctx)
    assert sent == [(message, ctx["report"])]


def test_a_source_that_fails_is_named_and_its_old_numbers_are_dropped(tmp_path):
    lines = "2026-01-01,6.5\n2026-01-08,6.6\n"
    now = datetime(2026, 1, 9, tzinfo=UTC)
    flow.run(tmp_path, client=FredStandIn(lines, "2026-01-07,4.0\n"), now=now)
    ctx = flow.run(tmp_path, client=FredStandIn(lines, broken=("DGS10", "MORTGAGE15US", "SUBLPDRCSM")), now=now)

    page = (tmp_path / "rates.html").read_text(encoding="utf-8")
    for name in ("10-year Treasury", "15-year fixed", "Fed survey of apartment lending"):
        assert f"{name}: could not be read this run (SourceRefused)" in page
    assert "15 years against 30" not in page and [label for label, _ in ctx["message"].sections[1].rows] == [
        "Rate", "In dollars", "Where it sits"]
    with warehouse.connect() as con:
        assert con.execute("select distinct series from raw.mortgage_rates").fetchall() == [("MORTGAGE30US",)]
        assert con.execute("select count(*) from raw.rate_context where series in ('DGS10', 'SUBLPDRCSM')").fetchone()[0] == 0

    with pytest.raises(SourceRefused):          # without the 30-year rate there is no report
        flow.run(tmp_path, client=FredStandIn(lines, broken=("MORTGAGE30US",)), now=now)


def test_sample_run_is_labelled_and_never_stale(tmp_path):
    ctx = flow.run(tmp_path, sample=True, now=datetime(2030, 1, 1, tzinfo=UTC))
    page = (tmp_path / "rates.html").read_text(encoding="utf-8")
    assert "Sample data, not real rates" in page and "Old data" not in page and "Freddie Mac" not in page
    assert ctx["message"].subject.startswith("Sample data: ")
    assert ctx["message"].footer == "Sample data, not real rates."
    assert "Missing." not in page and "15 years against 30" in page and "apartment loans harder" in page


def test_the_loan_day_is_marked_from_the_first_survey_on_or_after_it(tmp_path, monkeypatch):
    weeks = [date(2025, 1, 2) + timedelta(weeks=n) for n in range(53)]
    lines = "".join(f"{w},{7.0 if n < 20 else 6.0}\n" for n, w in enumerate(weeks))
    treasury = "".join(f"{w - timedelta(days=1)},4.0\n" for w in weeks)
    monkeypatch.setenv("SCOUT_LOAN_DATE", str(weeks[10] - timedelta(days=2)))       # an invented day
    flow.run(tmp_path, client=FredStandIn(lines, treasury), now=datetime(2026, 1, 2, tzinfo=UTC))
    page = (tmp_path / "rates.html").read_text(encoding="utf-8")
    assert "Your loan" in page and f"Week ending {weeks[10]:%B %d, %Y}: 7.00%" in page and "-1.00 points" in page

    flow.run(tmp_path / "sample", sample=True)
    assert "Your loan" not in (tmp_path / "sample" / "rates.html").read_text(encoding="utf-8")


def test_a_loan_day_the_data_does_not_cover_is_left_out():
    weeks = [(date(2025, 1, 2), 6.0), (date(2025, 1, 9), 6.5)]
    assert report.since_loan(date(2024, 1, 1), weeks, 100_000) is None
    assert report.since_loan(date(2025, 2, 1), weeks, 100_000) is None
    assert report.loan_day("soon") is None and report.loan_day("") is None


def test_your_loan_is_checked_saved_and_compared_with_todays_rate(tmp_path):
    details, errors = loan.check({"date": "2025-01-16", "amount": "$100,000", "rate": "6", "years": ""})
    assert not errors and details == {"date": date(2025, 1, 16), "amount": 100_000, "rate": 6.0}
    assert set(loan.check({"date": "soon", "amount": "5", "rate": "90"})[1]) == {"date", "amount", "rate"}
    loan.save(details, tmp_path / "loan.yml")
    assert loan.read(tmp_path / "loan.yml") == details

    weeks = [(date(2025, 1, 16), 6.0), (date(2026, 1, 15), 7.0)]
    found = report.your_mortgage(details, details["date"], weeks, date(2026, 1, 16))
    assert round(found["payment"], 2) == 599.55 and found["paid"] == 12 and round(found["balance"]) == 98_772
    assert found["difference"] > 0 and found["refinanced"] == report.monthly(found["balance"], 7.0, 29)

    loan.save({}, tmp_path / "loan.yml")
    assert loan.read(tmp_path / "loan.yml") == {}


def test_the_loan_page_saves_only_on_this_computer(tmp_path):
    client = create_app(tmp_path / "out", loan_file=tmp_path / "loan.yml").test_client()
    assert client.post("/loan", data={"amount": "100000"}).status_code == 403     # no Origin: another site
    sent = client.post("/loan", data={"amount": "100000", "date": "2025-01-16"}, headers={"Origin": "http://localhost"})
    assert sent.status_code == 302 and loan.read(tmp_path / "loan.yml")["amount"] == 100_000
    assert client.post("/loan", data={"amount": "abc"}, headers={"Origin": "http://localhost"}).status_code == 422


def test_your_own_amount_replaces_the_example_loans(tmp_path):
    loan.save({"amount": 123_000}, loan.FILE)
    now = datetime(2026, 1, 5, tzinfo=UTC)
    flow.run(tmp_path, client=FredStandIn(), now=now)
    page = (tmp_path / "rates.html").read_text(encoding="utf-8")
    assert "A $123,000 loan costs" in page and "$600,000" not in page
