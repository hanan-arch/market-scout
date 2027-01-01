"""The agent's message: new deals with every check, what it could not read, what it could not see."""
from datetime import timedelta

from scout.cars import facts
from scout.cars.feed import clock
from scout.core import report, warehouse
from scout.core.message import Card, Message, Section, check_lines
from scout.core.report import money

CARDS = 5               # shown in detail in the message, the rest as one line each
TONES = {"standout": "good", "match": "warn", "look": "plain"}


def terms_line(offer):
    tax = {True: " with tax", False: " + tax", None: ""}[offer["tax_included"]]
    fee = f", {money(offer['broker_fee'])} broker fee" if offer["broker_fee"] else ""
    miles = f"{offer['miles_per_year']:,} miles a year" if offer["miles_per_year"] else "mileage not stated"
    return (f"{money(offer['monthly'])} a month{tax}, {money(offer['due_at_signing'])} at signing{fee}, "
            f"{offer['term_months']} months, {miles}")


def car_line(offer):
    off = f"{offer['discount_pct']:g}% off" if offer.get("discount_pct") else None
    return ", ".join(part for part in (offer.get("model"), "demo or loaner" if offer["is_demo"] else "new",
                                       offer["color"], off, offer["region"] or "state not stated") if part)


def card(offer):
    ask = [f"{check.name}: {check.note}" for check in offer["checks"] if check.status == "unknown"]
    return Card(title=offer["title"], tag=offer["verdict"], tone=TONES[offer["verdict"]], subtitle=car_line(offer),
                figures=[("All-in / month", money(offer["effective_monthly"])),
                         ("Of MSRP", f"{offer['effective_pct']:.2f}%"), ("MSRP", money(offer["msrp"]))],
                lines=[("Terms", terms_line(offer)), ("Compared", offer["compared"]),
                       *check_lines(offer["checks"], unknown=None),
                       *([("Before you call", "; ".join(ask))] if ask else []),
                       *([("Buy instead", offer["buy"])] if offer.get("buy") else [])],
                link=offer["link"], link_text="Open the post")


def build_message(ctx, market):
    """A Message, or None when there is no new deal and nothing was missed."""
    alerts, name = ctx["alerts"], ctx["criteria"].name
    if not alerts and not ctx["gap"]:
        return None
    headline = (f"{len(alerts)} new {name} deal{'s' if len(alerts) != 1 else ''}" if alerts
                else f"{name}: some posts were not seen")
    sections = []
    if ctx["gap"]:
        sections.append(Section("Coverage gap", rows=[(ctx["gap"], "")]))
    if alerts:
        sections.append(Section("Best deal first", cards=[card(offer) for offer in alerts[:CARDS]]))
    if alerts[CARDS:]:
        sections.append(Section("More deals", rows=[
            (f"{money(o['effective_monthly'])} a month all-in, {o['effective_pct']:.2f}% of MSRP",
             f"{o['title']} {o['link']}")
            for o in alerts[CARDS:]]))
    if ctx["unreadable"]:
        sections.append(Section("Could not read the numbers", "These name the car. Worth a human look.",
                                rows=[(post.title, post.link) for post in ctx["unreadable"]]))
    if market:
        sections.append(Section("What this car leases for", rows=[
            ("Demo" if m["is_demo"] else "New", f"best {m['best_pct']:.2f}%, typical {m['typical_pct']:.2f}% of MSRP, "
             f"{m['offers']} offer{'s' if m['offers'] != 1 else ''} seen") for m in market]))
    if ctx["cheap"]:
        sections.append(Section("Cheap versions you are not hunting", rows=ctx["cheap"]))
    if ctx["private"] and ctx["private"].notes:
        sections.append(Section("What your collector said", rows=[(note, "") for note in ctx["private"].notes]))
    if ctx["facts"]:
        sections += facts.sections(ctx["facts"])
    wanted = ctx["criteria"]
    limit = f", up to {money(wanted.max_monthly)} a month all-in" if wanted.max_monthly else ""
    return Message(
        subject=("Sample data: " if ctx["sample"] else "") + headline
                + (f", best {money(alerts[0]['effective_monthly'])} a month all-in" if alerts else ""),
        headline=headline,
        summary=f"{'These posts are made up. ' if ctx['sample'] else ''}Checked {ctx['now']:%B %d, %H:%M} UTC, posts "
                f"since {clock(ctx['start'])}. Looking for {wanted.max_effective_pct:.2f}% of MSRP or less{limit}.",
        sections=sections,
        footer="All-in is the monthly payment plus the money due at signing and the broker fee, spread over the lease. "
               "Read from forum posts by a program, so open the post before you call.")


def write(ctx):
    with warehouse.connect() as con:
        market = warehouse.fetch_dicts(con, "select * from cars_market where search_name = ? order by is_demo",
                                       [ctx["criteria"].name])
        stored = warehouse.fetch_dicts(
            con, "select * from raw.lease_offers where search_name = ? and posted_at >= ? order by posted_at desc",
            [ctx["criteria"].name, ctx["now"].replace(tzinfo=None) - timedelta(days=30)])
    skipped = [offer for offer in ctx["new"] if offer["verdict"] == "skip"]
    if ctx["facts"]:
        ctx["alerts"] = [{**offer, "buy": facts.buy_instead(ctx["facts"], offer["msrp"])} for offer in ctx["alerts"]]
    ctx["message"] = build_message(ctx, market)
    shown_above = {offer["post_id"] for offer in ctx["new"]}
    earlier = list({offer["post_id"]: offer for offer in reversed(stored)
                    if offer["post_id"] not in shown_above}.values())[::-1]      # the newest terms of each post
    # Every new deal is listed: once this is sent, a later report will not show it again
    ctx["report"] = report.render("cars.html", ctx["output"] / "cars_alert.html", wanted=ctx["criteria"],
                                  alerts=ctx["alerts"], skipped=skipped, unreadable=ctx["unreadable"],
                                  transfers=ctx["transfers"], sold=len(ctx["sold"]), gap=ctx["gap"],
                                  market=market, earlier=earlier, now=ctx["now"], since=clock(ctx["start"]),
                                  sample=ctx["sample"],
                                  terms_line=terms_line, car_line=car_line, cheap=ctx["cheap"],
                                  notes=ctx["private"].notes if ctx["private"] else [],
                                  extra=facts.sections(ctx["facts"]) if ctx["facts"] else [])
    return ctx["report"]
