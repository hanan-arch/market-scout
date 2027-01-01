import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from xml.sax.saxutils import escape

import pytest
import requests

from scout.cars import facts, feed, flow, private_feed, score
from scout.cars.claude import ClaudeExtractor
from scout.cars.criteria import Criteria, load
from scout.cars.extract import LeaseTerms, mentions, read_color, read_incentives, read_offer, read_offers
from scout.core import notify
from scout.core.message import Message
from scout.core.settings import SetupError

NOW = datetime(2026, 12, 30, 15, tzinfo=UTC)
GLE = Criteria(name="GLE", make="Mercedes", model="GLE 450", exclude=["GLE 450e"], min_miles_per_year=7500)


def post(minutes_ago):
    return feed.Post("id", "t", "b", "l", NOW - timedelta(minutes=minutes_ago))


def test_effective_cost_includes_everything_paid():
    terms = LeaseTerms(msrp=80000, monthly=500, term_months=24, due_at_signing=3000)
    assert score.effective_monthly(terms) == 625
    assert score.effective_pct(terms) == 0.781


@pytest.mark.parametrize("text, wanted", [
    ("GLE450 4MATIC", True), ("gle-450 deal", True), ("GLE 450e only", False),
    ("GLE 450 and GLE 450e", True), ("GLE 350", False)])
def test_variant_is_not_mistaken_for_the_car(text, wanted):
    assert mentions(text, GLE) is wanted


def test_reads_forum_shorthand():
    terms = read_offer("MSRP $83,900, 24/10k, Monthly: $599 DAS: $1,900 Broker fee: $799. NJ")
    assert terms == LeaseTerms(83900, 599, 24, 1900, 799, 10000, "NJ", False)


def test_demo_odometer_is_not_the_mileage_allowance():
    terms = read_offer("Loaner, 3,200 miles. MSRP $88,250. 24 months, 10k miles/yr. "
                          "Payment $479, $2,400 due at signing")
    assert (terms.miles_per_year, terms.is_demo) == (10000, True)


def test_incomplete_terms_are_not_guessed():
    assert read_offer("GLE 450 for $600/mo, PM me") is None


@pytest.mark.parametrize("posts, expected", [
    ([post(200), post(5)], None),
    ([post(30), post(5)], "were not in the feed"),
    ([post(900), post(400)], "stale"),
    ([], "empty")])
def test_coverage_gaps_are_reported(posts, expected):
    gap = feed.coverage_gap(posts, NOW, feed.window_start(NOW, 75))
    assert gap is None if expected is None else expected in gap


def test_switching_car_drops_the_old_exclusions():
    wanted = load("configs/cars/examples/gle_450.yml", make="BMW", model="X5", max_monthly=800, regions=None)
    assert (wanted.name, wanted.exclude, wanted.max_monthly) == ("BMW X5", [], 800)


class FakeResponse:
    def __init__(self, terms):
        self.terms = terms

    def raise_for_status(self):
        pass

    def json(self):
        return {"content": [{"type": "tool_use", "input": self.terms}]}


def test_claude_is_only_called_when_patterns_fail(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    calls = []

    def fake_post(url, **request):
        calls.append(request["json"])
        return FakeResponse({"complete": True, "msrp": 80000, "monthly": 600,
                             "term_months": 24, "due_at_signing": 2000})

    reader = ClaudeExtractor(post=fake_post)
    assert reader("GLE 450", "MSRP $80,000 24/10k $600/mo $2,000 DAS", GLE)[0].monthly == 600
    assert calls == []
    assert reader("GLE 450", "six hundred a month, two grand up front", GLE)[0].due_at_signing == 2000
    assert len(calls) == 1


@pytest.mark.parametrize("answer", [
    {"complete": False, "monthly": 600},
    {"complete": True, "msrp": 80000, "monthly": 600, "term_months": 24},                            # no due at signing
    {"complete": True, "msrp": 800, "monthly": 600, "term_months": 24, "due_at_signing": 0}])         # not an MSRP
def test_claude_incomplete_or_absurd_answer_is_rejected(monkeypatch, answer):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    reader = ClaudeExtractor(post=lambda *a, **k: FakeResponse(answer))
    assert reader("GLE 450", "about 600", GLE) == []


def test_quoted_replies_are_dropped_and_lines_are_kept():
    text = feed.to_text("<blockquote><p>GLE 450 $500/mo</p></blockquote><p>Mine is</p><p>$600/mo &amp; up</p>")
    assert text == "Mine is\n$600/mo & up"


QUOTE = "MSRP $84,500 24/10k $655/mo $3,000 DAS NJ"


def write_feed(path, posts):
    """posts: (id, minutes before NOW, title, body)."""
    items = "".join(
        f"<item><title>{escape(title)}</title><link>https://forum.example.com/{post_id}</link><guid>{post_id}</guid>"
        f"<pubDate>{format_datetime(NOW - timedelta(minutes=ago))}</pubDate>"
        f"<description>{escape(f'<p>{body}</p>')}</description></item>" for post_id, ago, title, body in posts)
    path.write_text(f'<rss version="2.0"><channel>{items}</channel></rss>', encoding="utf-8")
    return str(path)


def sort_posts(posts, tmp_path):
    """Run the steps before the database, on a feed file."""
    ctx = {"feed": write_feed(tmp_path / "feed.rss", posts), "sample": False, "criteria": GLE, "now": NOW,
           "extractor": flow.extract.read_offers}
    for step in (flow.read, flow.check_coverage, flow.extract_and_score):
        step(ctx)
    return {"offers": [offer["post_id"] for offer in ctx["offers"]],
            **{place: [p.post_id for p in ctx[place]] for place in ("unreadable", "transfers", "sold")}}


@pytest.mark.parametrize("title, body, place", [
    ("GLE 450", QUOTE, "offers"),
    ("SOLD: GLE 450", QUOTE, "sold"),
    ("GLE 450", QUOTE + "<br>No longer available", "sold"),
    ("SOLD: X5. GLE 450 still here", "GLE 450 " + QUOTE, "offers"),                         # the X5 is sold, not ours
    ("Inventory", "GLE 450 black SOLD<br>GLE 450 white $655/mo, PM me", "unreadable"),      # one is left
    ("GLE 450 lease transfer", QUOTE + " 15 months left", "transfers"),
    ("GLE 450", "$655/mo, PM me for the rest", "unreadable")])
def test_each_post_lands_in_one_place(title, body, place, tmp_path):
    expected = {name: ["p1"] if name == place else [] for name in ("offers", "unreadable", "transfers", "sold")}
    assert sort_posts([("p0", 100, "Chat", "hi"), ("p1", 5, title, body)], tmp_path) == expected


def test_report_shows_every_kind_of_post_and_a_second_run_does_not_repeat_the_alert(tmp_path):
    source = write_feed(tmp_path / "feed.rss", [
        ("old", 100, "Chat", "hi"),
        ("list", 50, "Two cars today", "GLE 450 black MSRP $84,500 24/10k $655/mo $3,000 DAS<br>"
                                       "X5 MSRP $76,000 36/10k $689/mo $2,900 DAS<br>"
                                       "GLE 450 white MSRP $86,000 24/10k $599/mo $2,000 DAS"),
        ("gone", 40, "SOLD GLE 450", QUOTE),
        ("swap", 30, "GLE 450 swap", "Take over my lease, $500/mo"),
        ("vague", 20, "GLE 450 question", "$600/mo, fair?")])

    def run(minutes_later):
        return flow.run("configs/cars/examples/gle_450.yml", source, tmp_path / "out", now=NOW + timedelta(minutes=minutes_later))

    first = run(0)
    page = (tmp_path / "out" / "cars_alert.html").read_text(encoding="utf-8")
    assert [offer["msrp"] for offer in first["alerts"]] == [86000, 84500]        # best first, no X5
    assert "2 new Mercedes GLE 450 deals" in page
    unread, transfers = page.split("Could not read the numbers")[1].split("Lease transfers")
    assert "GLE 450 question" in unread and "GLE 450 swap" in transfers
    assert "1 post marked as sold" in page
    assert first["message"].subject.startswith("2 new Mercedes GLE 450 deals, best $")
    cards = first["message"].sections[0].cards
    assert [card.link for card in cards] == ["https://forum.example.com/list"] * 2
    assert dict(cards[0].lines)["Checks"] == "4 of 8 passed"            # state, tax, fee and incentives are not stated

    notify.send(None, first)
    second = run(15)                                                             # the posts are still in the window
    assert (len(second["offers"]), second["alerts"], second["message"]) == (2, [], None)
    assert "Nothing new" in (tmp_path / "out" / "cars_alert.html").read_text(encoding="utf-8")


def test_every_deal_is_listed_because_a_deal_is_only_shown_once(tmp_path):
    body = "<br>".join(f"GLE 450 MSRP $84,500 24/10k ${600 + n}/mo $3,000 DAS" for n in range(7))
    source = write_feed(tmp_path / "feed.rss", [("old", 100, "Chat", "hi"), ("p1", 5, "Inventory", body)])
    flow.run("configs/cars/examples/gle_450.yml", source, tmp_path / "out", now=NOW)
    assert (tmp_path / "out" / "cars_alert.html").read_text(encoding="utf-8").count("forum.example.com/p1") == 7


def test_a_gap_is_sent_even_without_a_deal(tmp_path):
    source = write_feed(tmp_path / "feed.rss", [("p1", 5, "Chat", "hi")])
    message = flow.run("configs/cars/examples/gle_450.yml", source, tmp_path / "out", now=NOW)["message"]
    assert message.subject == "Mercedes GLE 450: some posts were not seen"
    assert "not in the feed" in message.sections[0].rows[0][0]


@pytest.mark.parametrize("text, color, incentives", [
    ("Black on tan, Fleet required", "black on tan", "Fleet"),
    ("Black Friday deal, white glove delivery, no loyalty needed", None, None),
    ("AAA or Costco, GREEN", "green", "AAA, Costco")])
def test_color_and_incentives(text, color, incentives):
    assert (read_color(text), read_incentives(text)) == (color, incentives)


def test_what_a_post_does_not_say_is_never_a_pass():
    status = {check.name: check.status for check in score.checks(LeaseTerms(80000, 500, 24, 3000), GLE)}
    assert status == {"New or demo": "pass", "State": "unknown", "Miles": "fail", "Budget": "pass",
                      "Price for the car": "pass", "Tax": "unknown", "Broker fee": "unknown", "Incentives": "unknown"}


def test_benchmark_gap_in_dollars():
    assert score.against_benchmark(LeaseTerms(80000, 500, 24, 3000), GLE) == "$1 a month above the 0.78% benchmark"


def test_only_web_addresses_become_links():
    item = "<item><title>t</title><guid>1</guid><link>javascript:alert(1)</link><pubDate>Wed, 30 Dec 2026 15:00:00 GMT</pubDate></item>"
    assert feed.parse(f"<rss><channel>{item}</channel></rss>")[0].link == ""


@pytest.mark.parametrize("breaks", ["model", "slack"])
def test_a_deal_is_kept_until_its_message_is_sent(breaks, tmp_path, monkeypatch):
    def fail(*_):
        raise RuntimeError("broken")

    def run(posts, now):
        source = write_feed(tmp_path / "feed.rss", posts)
        ctx = flow.run("configs/cars/examples/gle_450.yml", source, tmp_path / "out", now=now)
        notify.send("slack", ctx)
        return ctx

    sent = []
    deal = ("deal", 5, "GLE 450", QUOTE)
    with monkeypatch.context() as broken:
        broken.setattr(notify, "CHANNELS", {"slack": fail if breaks == "slack" else lambda *args: sent.append(args)})
        if breaks == "model":
            broken.setattr(flow, "model", fail)
        with pytest.raises(RuntimeError, match="broken"):
            run([("old", 100, "Chat", "hi"), deal], NOW)
    assert sent == []

    monkeypatch.setattr(notify, "CHANNELS", {"slack": lambda *args: sent.append(args)})
    chat = [("old", 100, "Chat", "hi"), ("chat", 5, "Chat", "hi")]                # the deal has left the feed
    later = run(chat, NOW)
    assert [offer["post_id"] for offer in later["alerts"]] == ["deal"] and len(sent) == 1
    assert later["alerts"][0]["checks"] == score.checks(read_offer(QUOTE), later["criteria"])
    assert run(chat, NOW)["alerts"] == [] and len(sent) == 1                      # and it is not sent twice


OLD, CHAT = ("old", 100, "Chat", "hi"), ("chat", 0, "Chat", "hi")


def run_at(hours, posts, tmp_path, send=True):
    """One run, some hours after NOW. The minutes in posts still count back from NOW."""
    source = write_feed(tmp_path / "feed.rss", posts)
    ctx = flow.run("configs/cars/examples/gle_450.yml", source, tmp_path / "out", now=NOW + timedelta(hours=hours))
    if send:
        notify.send(None, ctx)
    return ctx


def test_a_run_after_a_break_reads_everything_since_the_last_one(tmp_path):
    assert run_at(0, [OLD, CHAT], tmp_path)["start"] == NOW - timedelta(minutes=75)      # the first run
    night = [OLD, CHAT, ("night", -120, "GLE 450", QUOTE), ("late", -470, "Chat", "hi")]
    morning = run_at(8, night, tmp_path)                                    # the deal is 6 hours old by now
    assert [offer["post_id"] for offer in morning["alerts"]] == ["night"] and morning["gap"] is None
    assert morning["start"] == NOW and "posts since Dec 30, 15:00 UTC" in morning["message"].summary
    hour_later = run_at(9, [*night, ("new", -535, "Chat", "hi")], tmp_path)
    assert hour_later["start"] == NOW + timedelta(hours=9, minutes=-75) and hour_later["message"] is None


def test_hours_the_feed_no_longer_holds_are_named(tmp_path):
    run_at(0, [OLD, CHAT], tmp_path)
    gap = run_at(8, [("a", -300, "Chat", "hi"), ("b", -470, "Chat", "hi")], tmp_path)["gap"]
    assert gap == "posts between Dec 30, 15:00 UTC and Dec 30, 20:00 UTC were not in the feed"


def test_only_what_was_really_read_counts_as_read(tmp_path):
    run_at(0, [OLD, CHAT], tmp_path)
    run_at(2, [OLD, CHAT, ("x", -110, "Chat", "hi")], tmp_path, send=False)       # did not finish
    cached = run_at(5, [OLD, CHAT], tmp_path)                                     # an old copy of the feed
    assert cached["start"] == NOW and "stale" in cached["gap"]
    run_at(6, [], tmp_path)                                                       # an empty feed
    caught_up = run_at(7, [OLD, CHAT, ("deal", -60, "GLE 450", QUOTE), ("y", -410, "Chat", "hi")], tmp_path)
    assert caught_up["start"] == NOW and [offer["post_id"] for offer in caught_up["alerts"]] == ["deal"]


def test_each_car_remembers_its_own_place(tmp_path):
    run_at(0, [OLD, CHAT], tmp_path)
    source = write_feed(tmp_path / "feed.rss", [OLD, CHAT])
    other = flow.run("configs/cars/examples/bmw_x5.yml", source, tmp_path / "out", now=NOW + timedelta(hours=8))
    assert other["start"] == NOW + timedelta(hours=8, minutes=-75)


BOTH = load("configs/cars/examples/gle_450.yml")


def private_file(tmp_path, **parts):
    feed_file = {"version": 1, "written_at": NOW.isoformat(), "checked_to": NOW.isoformat(),
                 "checked_from": (NOW - timedelta(hours=2)).isoformat(), **parts}
    path = tmp_path / "lease_feed.json"
    path.write_text(json.dumps(feed_file), encoding="utf-8")
    return str(path)


def offer(**changes):
    return {"id": "q1", "title": "Dealer quote", "posted_at": NOW.isoformat(), "model": "GLE 450", "msrp": 84000,
            "monthly": 600, "term_months": 24, "due_at_signing": 3000, "miles_per_year": 10000, **changes}


def private_run(tmp_path, now=NOW, **parts):
    return flow.run("configs/cars/examples/gle_450.yml", private_file(tmp_path, **parts), tmp_path / "out", now=now)


def test_private_feed_posts_offers_and_notes(tmp_path):
    ctx = private_run(
        tmp_path, notes=["the collector saw one"],
        posts=[{"id": "p1", "title": "GLE 450e", "body": f"<p>{QUOTE.replace('NJ', 'CA residents only')}</p>",
                "posted_at": NOW.isoformat(), "link": "javascript:alert(1)"}],
        offers=[offer(msrp_estimated=True, monthly=400),
                offer(id="q2", monthly=5), offer(id="q3", model="X5")])
    assert {(a["post_id"], a["model"]) for a in ctx["alerts"]} == {("p1", "GLE 450e"), ("q1", "GLE 450")}
    assert [post.post_id for post in ctx["unreadable"]] == ["q2"]           # 5 a month is not a price; X5 is not ours
    estimated = next(a for a in ctx["alerts"] if a["post_id"] == "q1")
    assert estimated["verdict"] == "match"                                   # never a standout on a guessed sticker
    quoted = next(a for a in ctx["alerts"] if a["post_id"] == "p1")
    assert (quoted["notes"], quoted["link"]) == ("CA residents only", "")
    assert "benchmark GLE 450 ($645 all-in)" in quoted["compared"]
    page = (tmp_path / "out" / "cars_alert.html").read_text(encoding="utf-8")
    assert "the collector saw one" not in page and ctx["gap"] is None     # its own notes stay off the page


def test_private_feed_gaps_are_reported(tmp_path):
    late = private_run(tmp_path, now=NOW + timedelta(hours=5), gaps=["two pages failed"])
    assert "two pages failed" in late["gap"] and "is the collector running" in late["gap"]
    unsaid = private_run(tmp_path, checked_from=None)
    assert "does not say which hours" in unsaid["gap"]


def test_a_broken_private_feed_says_so(tmp_path):
    (tmp_path / "bad.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SetupError, match="is not a private feed"):
        flow.run("configs/cars/examples/gle_450.yml", str(tmp_path / "bad.json"), tmp_path / "out", now=NOW)


def test_an_edited_price_is_a_new_deal_and_the_same_price_is_not(tmp_path):
    assert len(private_run(tmp_path, offers=[offer()])["alerts"]) == 1
    notify.send(None, private_run(tmp_path, offers=[offer()]))
    assert private_run(tmp_path, offers=[offer()])["alerts"] == []
    assert [a["monthly"] for a in private_run(tmp_path, offers=[offer(monthly=550)])["alerts"]] == [550]


def test_a_wanted_color_is_shown_even_when_the_price_is_high():
    terms = LeaseTerms(80000, 900, 24, 3000, miles_per_year=10000, color="green")
    assert score.judge(terms, GLE)[0] == "skip"
    assert score.judge(terms, replace(GLE, wanted_colors=["Green"]))[0] == "look"
    assert score.judge(terms, replace(GLE, wanted_colors=["green"], min_miles_per_year=20000))[0] == "skip"


def test_a_cheap_coupe_gets_one_line_and_is_not_an_offer(tmp_path):
    ctx = private_run(tmp_path, posts=[{"id": "c", "title": "Deal", "posted_at": NOW.isoformat(),
                                        "body": "GLE 450 Coupe MSRP $90,000 24/10k $400/mo $2,000 DAS"}])
    assert ctx["offers"] == [] and ctx["cheap"][0][0].startswith("GLE 450 Coupe: 0.54%")


def test_demo_miles_and_discount_are_read():
    body = "Loaner with 3,200 miles, 12% off. MSRP $88,250 24/10k $479/mo $2,400 DAS"
    terms = read_offers("GLE 450", body, BOTH)[0]
    assert (terms.odometer_miles, terms.discount_pct) == (3200, 12)


def test_tax_can_be_estimated():
    taxed = replace(GLE, tax_rate=0.08)
    tax = next(c for c in score.checks(LeaseTerms(80000, 500, 24, 3000, tax_included=False), taxed) if c.name == "Tax")
    assert "about 0.83% of MSRP" in tax.note


G19 = """<table><thead><tr><th id="I3" colspan="2">2026</th></tr>
<tr><th id="L4" headers="I3">Aug<sup>r</sup></th><th id="M4" headers="I3">Sep</th></tr></thead>
<tr><th> New car loans </th></tr><tr><th> 60-month</th><td headers="A13 I3 L4 A16"> 7.25 </td>
<td headers="A13 I3 M4 A16"> n.a. </td></tr></table>"""


def test_car_facts_come_from_official_answers_and_a_failure_is_named(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOUT_CARS_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("SCOUT_CARS_FACTS")

    def get(url):
        if "fueleconomy" in url:
            raise requests.ConnectionError("down")
        if "federalreserve" in url:
            return G19
        if "products/vehicle" in url:
            return json.dumps({"results": []})
        found = [{"NHTSACampaignNumber": "1", "Component": "BRAKES", "Summary": "s", "parkIt": False}]
        return json.dumps({"results": found if "model=GLE450&" in url else []})

    ctx = {"sample": False, "criteria": BOTH, "now": NOW, "get": get}
    facts.collect(ctx)
    found = ctx["facts"]
    assert found["loan"] == {"rate": 7.25, "period": "Aug 2026"}
    assert [r["campaign"] for r in found["recalls"]] == ["1", "1"]          # once for each model year
    assert found["missing"] == ["EPA fuel economy"]
    rows = dict(facts.sections(found)[0].rows)
    assert "Not checked" in rows
    assert "$1,594 a month" in facts.buy_instead(found, 80000)


def test_fuel_economy_answers_with_one_item_or_many(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOUT_CARS_CACHE", str(tmp_path))

    def get(url):
        if "menu/model" in url:
            return json.dumps({"menuItem": [{"value": "GLE450 4Matic"}, {"value": "GLE450 4Matic Coupe"}]})
        if "menu/options" in url:
            return json.dumps({"menuItem": {"value": "7"}})
        return json.dumps({"comb08": "22", "fuelCost08": "2900", "rangeA": "0"})

    rows = facts.economy("Mercedes-Benz", "GLE 450", [2026], get)
    assert [(r["model"], r["mpg"]) for r in rows] == [("GLE450 4Matic", 22)]


def test_mac_notification_never_runs_text_as_code():
    ran = []
    notify.mac(Message('x" & (do shell script "y")', "headline", "", [], ""), "r", run=lambda args, **k: ran.append(args))
    assert "do shell script" not in ran[0][2]


def test_the_next_search_is_only_a_config_file(tmp_path):
    config = tmp_path / "next.yml"
    config.write_text("name: Tesla Model Y\nmake: Tesla\nmodel: Model Y\nvariants: [Model Y Performance]\n"
                      "max_effective_pct: 1.2\n", encoding="utf-8")
    source = private_file(tmp_path, posts=[{
        "id": "p", "title": "Two cars", "posted_at": NOW.isoformat(),
        "body": "Model Y MSRP $50,000 36/10k $450/mo $2,000 DAS\nGLE 450 MSRP $84,500 24/10k $655/mo $3,000 DAS\n"
                "Model Y Performance MSRP $60,000 36/10k $600/mo $2,000 DAS"}])
    ctx = flow.run(config, source, tmp_path / "out", now=NOW)
    assert [(a["model"], a["msrp"]) for a in ctx["alerts"]] == [("Model Y", 50000), ("Model Y Performance", 60000)]


def test_emoji_codes_leave_titles_and_times_stay():
    assert feed.clean_title(":necktie: Broker deal:1st_place_medal: ends 10:30:00 :+1:") == "Broker deal ends 10:30:00"


def test_a_private_feed_is_shown_in_plain_words(tmp_path):
    file = tmp_path / "feed.json"
    file.write_text(json.dumps({
        "written_at": "2026-12-30T14:00:00Z", "gaps": ["only goes back to 2026-12-29T21:53:10Z"],
        "posts": [{"id": "1", "title": ":necktie: Deal", "posted_at": "2026-12-30T13:00:00Z"}]}))
    loaded = private_feed.load(file, GLE, NOW)
    assert loaded.posts[0].title == "Deal"
    assert loaded.gaps == ["only goes back to Dec 29, 21:53 UTC"]
