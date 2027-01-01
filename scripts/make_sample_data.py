"""Build the sample files. Every building, post and rate here is invented.

Real listing data belongs to the listing sites, so it is not published in this repo.
The mess is on purpose: one building on two sites, prices as text, missing units,
a price cut, a listing that disappears, a missing week.
"""
import csv
import io
import json
import math
import random
from datetime import UTC, date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "sample_data"
DAYS = [date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 30)]
CITIES = {"Jersey City": (235, .015), "Union City": (200, .0175), "Newark": (215, .013),
          "Elizabeth": (225, .0135), "North Bergen": (260, .014), "East Orange": (215, .02),
          "Yonkers": (270, .02), "New Rochelle": (290, .0165), "Bridgeport": (180, .025), "Bayonne": (235, .0145)}
STREETS = ["Example Ave", "Sample St", "Placeholder Rd", "Fictional Pl", "Demo Ter"]


def buildings(rng, count=90):
    for i in range(count):
        city = rng.choice(list(CITIES))
        per_unit, tax = CITIES[city]
        units = rng.choices([2, 3, 4, 5, 6, 8], [25, 30, 20, 8, 12, 5])[0]
        price = round(units * per_unit * 1000 * rng.uniform(.72, 1.35) / 5000) * 5000 - rng.choice([0, 100, 1000])
        yield {"id": 10000 + i, "address": f"{rng.randint(2, 980)} {rng.choice(STREETS)}", "city": city,
               "units": units, "beds": units * rng.choice([2, 2, 3]), "price": price,
               "tax": round(price * tax * rng.uniform(.85, 1.15)),
               "rent": round(units * rng.uniform(1700, 2400), -1) if rng.random() < .3 else None,
               "tenant_heat": rng.random() < .35,
               "site": rng.choices(["redfin", "loopnet", "crexi"], [60, 20, 20])[0],
               "listed": DAYS[0] - timedelta(days=rng.randint(1, 120)),
               "starts": rng.choices([0, 1, 2], [84, 8, 8])[0], "ends": 1 if rng.random() < .05 else 2,
               "cut_day": rng.choice([1, 2]) if rng.random() < .15 else None, "cut": rng.uniform(.03, .12)}


def homes():
    rng = random.Random(7)
    stock = list(buildings(rng))
    twins = [{**b, "id": b["id"] + 50000, "site": "crexi" if b["site"] != "crexi" else "redfin",
              "address": b["address"].upper().replace(" AVE", " AVENUE").replace(" ST", " STREET")}
             for b in rng.sample(stock, 9)]
    for index, day in enumerate(DAYS):
        folder = OUT / "homes" / day.isoformat()
        folder.mkdir(parents=True, exist_ok=True)
        today = []
        for b in stock + twins:
            if b["starts"] <= index <= b["ends"]:
                cut = b["cut_day"] is not None and index >= b["cut_day"]
                today.append({**b, "now": round(b["price"] * (1 - b["cut"]) / 1000) * 1000 if cut else b["price"]})
        sheet = io.StringIO()
        writer = csv.writer(sheet, lineterminator="\n")
        writer.writerow(["PROPERTY TYPE", "ADDRESS", "CITY", "PRICE", "BEDS", "MLS#", "UNITS", "ANNUAL TAX", "MONTHLY RENT", "LISTED ON", "URL"])
        for n, b in enumerate(x for x in today if x["site"] == "redfin"):
            writer.writerow(["Multi-Family", b["address"], b["city"], b["now"], b["beds"], b["id"],
                             "" if n == 5 else b["units"], b["tax"], b["rent"] or "", b["listed"],
                             f"https://example.com/listing/{b['id']}"])
        (folder / "redfin.csv").write_text(sheet.getvalue())
        loopnet = [x for x in today if x["site"] == "loopnet"]
        for n, b in enumerate(loopnet):
            b["label"] = "Price undisclosed" if n == 3 else f"${b['now']:,}"
        cards = "\n".join(
            f'<article data-id="{b["id"]}"><h2 data-field="address">{b["address"]}</h2><p data-field="city">{b["city"]}</p>'
            f'<p data-field="price">{b["label"]}</p><p data-field="units">{b["units"]} Units</p>'
            f'<p data-field="tax">{b["tax"]:,}</p><time data-field="listed">{b["listed"]}</time></article>'
            for b in loopnet)
        (folder / "loopnet.html").write_text(f"<html><body>\n{cards}\n</body></html>\n")
        (folder / "crexi.json").write_text(json.dumps({"data": [
            {"id": b["id"], "address": {"street": b["address"], "city": b["city"]}, "units": b["units"], "bedrooms": b["beds"],
             "askingPrice": b["now"], "annualTaxes": b["tax"], "monthlyRent": b["rent"],
             "heatPaidBy": "tenant" if b["tenant_heat"] else "landlord", "listedOn": b["listed"].isoformat()}
            for b in today if b["site"] == "crexi"]}, indent=1) + "\n")


CHECKED = [  # what a person found, for two of the invented buildings
    ("103 Sample St", "New Rochelle", "Legal units", "pass", "The certificate says 2 units"),
    ("103 Sample St", "New Rochelle", "Condition", "warn", "Kitchens from the 1990s, new boiler"),
    ("103 Sample St", "New Rochelle", "Open violations", "pass", "None open"),
    ("103 Sample St", "New Rochelle", "Flood zone", "pass", "Zone X"),
    ("103 Sample St", "New Rochelle", "Street View", "pass", "Quiet block, houses kept up"),
    ("765 Fictional Pl", "New Rochelle", "Legal units", "fail", "The certificate says 3 units, the listing says 4"),
]


def decided():
    """One made-up decision, to show what it does."""
    with open(OUT / "homes" / "decisions.csv", "w", encoding="utf-8", newline="") as file:
        csv.writer(file, lineterminator="\n").writerows([
            ("address", "city", "decision", "note", "decided_on"),
            ("545 Demo Ter", "Union City", "tour", "Visit booked. Ask about the boiler.", "2026-12-28")])


def checked():
    with open(OUT / "homes" / "checked.csv", "w", encoding="utf-8", newline="") as file:
        csv.writer(file, lineterminator="\n").writerows([("address", "city", "check", "status", "note"), *CHECKED])


POSTS = [  # minutes before 15:00 UTC, title, body
    (190, "Weekly chat thread", "Anyone else waiting for January programs?"),
    (82, "2026 GLE 450 in Ohio", "MSRP: $84,500. 24/7.5k. $655/mo, $3,000 DAS. OH"),
    (70, "Fresh GLE450 4MATIC, black on black, NJ", "MSRP $83,900, 24/10k, Monthly: $599 DAS: $1,900 Broker fee: $799. Fleet or AAA required. NJ plates ok."),
    (64, "GLE 450e plug-in special", "GLE 450e MSRP $86,000 24/10k $520/mo $2,500 DAS NY"),
    (58, "GLE 450 loaner, 3,200 miles", "Loaner. MSRP $88,250. 24 months, 10k miles/yr. Payment $479, $2,400 due at signing. Broker fee $899. CT"),
    (47, "Dealer quote on GLE 450, fair?", "MSRP $85,000 36/10k they want $1,050/mo with $4,000 DAS in NY"),
    (40, "X5 xDrive40i build, NJ", "New. MSRP $76,500, 36/10k, $689/mo, $2,900 DAS, broker fee $600. NJ"),
    (33, "GLE 450, low miles lease", "MSRP $82,000 24/5k $560/mo $2,000 DAS PA"),
    (26, "Anyone signed a GLE 450 this week?", "Dealer said high fives all in, one pay possible, PM me for numbers"),
    (18, "X5 xDrive40i loaner", "Loaner MSRP $79,000 24/10k $610/mo $1,500 DAS CT"),
    (9, "GLE 450 and GLE 450e both available", "GLE 450: MSRP $86,400, 36/10k, $719/mo, $2,750 due at signing + tax, concierge fee $500. White on tan. PA"),
    (72, "2027 GLE 350 4MATIC, NJ", "MSRP $66,500 24/10k $399/mo $2,500 DAS NJ"),
    (52, "GLE 350 broker offer, white", "MSRP $68,200, 36/10k, $489/mo, $3,000 DAS, broker fee $500. White. NY"),
    (30, "GLE350 loaner, 2,800 miles", "Loaner. MSRP $70,100 24/10k $429/mo $2,400 DAS CT"),
    (21, "GLE 350 quote, fair?", "MSRP $65,000 36/10k they want $899/mo with $3,500 DAS in PA"),
    (12, "Shopping for a GLE 350", "Is $500/mo realistic on a GLE 350?"),
]


def cars():
    from datetime import datetime
    from email.utils import format_datetime
    from xml.sax.saxutils import escape
    now = datetime(2026, 12, 30, 15, tzinfo=UTC)
    items = "\n".join(
        f"<item><title>{escape(title)}</title><link>https://forum.example.com/t/{i}</link><guid>post-{i}</guid>"
        f"<pubDate>{format_datetime(now - timedelta(minutes=ago))}</pubDate>"
        f"<description>{escape('<p>' + body + '</p>')}</description></item>"
        for i, (ago, title, body) in enumerate(POSTS, start=101))
    (OUT / "cars" / "forum_posts.rss").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel><title>Sample lease forum</title>\n{items}\n</channel></rss>\n')


def rates():
    rng = random.Random(11)
    weeks = [date(2024, 12, 26) + timedelta(weeks=i) for i in range(105)]
    drift = [6.6 + .45 * math.sin(i / 14) + .05 * rng.uniform(-1, 1) for i in range(105)]
    # Older weeks, so there is a 5-year range to sit in. Their own generator, so the weeks above never change.
    old = random.Random(12)
    earlier = [weeks[0] - timedelta(weeks=i) for i in range(170, 0, -1)]
    level = [drift[0] - 1.6 * math.sin(math.pi * i / 170) + .05 * old.uniform(-1, 1) for i in range(170)]
    weeks, drift = earlier + weeks, level + drift
    for series, gap in (("MORTGAGE30US", 0), ("MORTGAGE15US", .72)):
        lines = [f"observation_date,{series}"]
        lines += [f"{week},{'.' if i == 210 else format(rate - gap, '.2f')}" for i, (week, rate) in enumerate(zip(weeks, drift, strict=True))]
        (OUT / "rates" / f"{series}.csv").write_text("\n".join(lines) + "\n")
    # A Treasury yield for the weekdays each survey covers, and a lending survey each quarter.
    lines = ["observation_date,DGS10"]
    for i, (week, rate) in enumerate(zip(weeks, drift, strict=True)):
        spread = 2.3 + .35 * math.sin(i / 23)
        lines += [f"{week - timedelta(days=back)},{rate - spread + .04 * old.uniform(-1, 1):.2f}"
                  for back in range(7, 0, -1) if (week - timedelta(days=back)).weekday() < 5]
    (OUT / "rates" / "DGS10.csv").write_text("\n".join(lines) + "\n")
    lines = ["observation_date,SUBLPDRCSM"]
    lines += [f"{date(year, month, 1)},{30 * math.sin((year - 2021) * 1.4 + month / 9) + old.uniform(-3, 3):.1f}"
              for year in range(2021, 2027) for month in (1, 4, 7, 10)]
    (OUT / "rates" / "SUBLPDRCSM.csv").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    homes(), checked(), decided(), cars(), rates()
