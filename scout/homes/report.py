"""The deal brief: the best deals with the full analysis, and what changed since the last run.

The page holds everything. The message holds the same deals, shorter, for email or Slack.
"""
import csv
import json

from scout.core import report, settings, warehouse
from scout.core.message import Card, Check, Message, Section, check_lines
from scout.core.report import money, percent
from scout.homes import story
from scout.homes.listing import property_key

DEALS = 10              # with the full analysis
CARDS = 5               # shown in detail in the message, the rest as one line each
TONES = {"Pursue": "good", "Low offer": "warn", "Pass": "plain"}


def where(d):
    return f"{d['address']}, {d['city']}"


def headline(counts):
    best = counts["Pursue"]
    return f"{best} deal{'s' if best != 1 else ''} worth an offer" if best else "Nothing worth full price"


def card(d, checks):
    """One deal, the way the email and Slack show it."""
    facts = [f"{d['units']} units", f"{d['minutes_to_midtown']} min to Midtown", d["listed_on_sites"],
             f"{d['days_listed']} days listed" if d["days_listed"] is not None else None,
             "new" if d["is_new"] else None]
    lines = []
    if d["max_offer"]:
        lines.append(("At our max", f"{money(d['cash_flow_at_max'])} a month on {money(d['cash_needed_at_max'])} cash "
                                    f"({percent(d['cash_on_cash_at_max'])}). "
                                    f"Confidence in the data: {d['confidence']}"))
    if warning := story.upside_warning(d):
        lines.append(("Careful", warning))
    lines += [("For", point) for point in story.speaks_for(d)[:2]]
    lines += [("Against", point) for point in story.speaks_against(d)[:2]]
    if d["max_offer"]:
        lines.append(("Five years", f"{percent(d['yearly_return_at_ask'])} a year at asking, "
                                    f"{percent(d['yearly_return_at_max'])} at our max, "
                                    f"{percent(d['index_return'])} in an index fund"))
    return Card(title=f"{d['deal_rank']}. {where(d)}", tag=d["verdict"], tone=TONES[d["verdict"]],
                subtitle=", ".join(fact for fact in facts if fact),
                figures=[("Asking", money(d["asking_price"])), ("Our max", money(d["max_offer"])),
                         ("Open at", money(d["opening_offer"]))],
                lines=lines + check_lines(checks), link=d["link"], link_text="See the listing")


def build_message(ctx, deals, checks, changes, counts):
    top = [d for d in deals if not d["decision"]][:DEALS]
    decided = [d for d in deals if d["decision"]]
    best = (top or deals)[0]
    sections = [Section(f"Top {len(top[:CARDS])}", "Ranked by verdict, then by our max against the asking price.",
                        cards=[card(d, checks[d["property_key"]]) for d in top[:CARDS]])]
    if top[CARDS:]:
        sections.append(Section("Next in line", rows=[
            (f"{d['deal_rank']}. {where(d)}", f"{d['verdict']}, {d['units']} units, asking {money(d['asking_price'])}, "
             f"our max {money(d['max_offer'])}"
             + (f". {warning}" if (warning := story.upside_warning(d)) else "")) for d in top[CARDS:]]))
    if decided:
        sections.append(Section("Already decided", rows=[
            (where(d), f"{d['decision']}{': ' + d['decision_note'] if d['decision_note'] else ''}") for d in decided]))
    if changes:
        sections.append(Section("Sellers who changed the price", rows=[
            (where(c), f"{money(c['previous_price'])} to {money(c['new_price'])} "
                       f"({percent(c['change_pct'])}), {c['verdict']}")
            for c in changes]))
    if ctx["gaps"]:
        sections.append(Section("Not everything was read", rows=[(gap, "") for gap in ctx["gaps"]]))
    sample = "Sample data: " if ctx["sample"] else ""
    return Message(
        subject=f"{sample}Deal brief {best['run_date']:%b %d}: {headline(counts)[0].lower()}{headline(counts)[1:]}, "
                f"top is {where(best)}",
        headline=headline(counts),
        summary=f"{'These buildings are made up. ' if ctx['sample'] else ''}{best['run_date']:%A, %B %d}. "
                f"{len(deals)} buildings priced, {counts['Low offer']} worth a low offer, "
                f"{sum(d['is_new'] for d in deals)} new, "
                f"{len(changes)} price change{'s' if len(changes) != 1 else ''}.",
        sections=sections,
        footer="The full report has every check, the three cases and the questions to ask. "
               "Estimates for screening, not investment advice.")


def group(rows, key="property_key"):
    """Rows -> {property: its rows}, in the same order."""
    groups = {}
    for row in rows:
        groups.setdefault(row[key], []).append(row)
    return groups


def by_line(rows):
    """One building's statement rows -> one line per item, with the yearly amount at each price."""
    lines = {}
    for row in rows:
        line = lines.setdefault(row["position"], {"label": row["line"], "kind": row["kind"], "yearly": {}})
        line["yearly"][row["price_name"]] = row["yearly"]
    # a line that is zero at every price (no heat, no flood zone) is left out
    return [line for _, line in sorted(lines.items()) if any(line["yearly"].values())]


def verdict_rule():
    """The two shares of asking price behind the verdicts, read from the file dbt reads them from."""
    rule = settings.read(settings.ROOT / "dbt" / "dbt_project.yml")["vars"]
    return {"pursue": rule["pursue_ratio"], "low_offer": rule["low_offer_ratio"]}


def building_facts(con, said_file):
    """What the summary needs beyond the prices: size and age, last sale, condition, and the listing's words."""
    facts = {}
    for row in warehouse.fetch_dicts(con, "select property_key, beds, year_built from int_homes__current_listings"):
        facts[row["property_key"]] = row
    for row in warehouse.fetch_dicts(con, "select property_key, bought_on, bought_price from raw.public_records"):
        facts.setdefault(row["property_key"], {}).update(row)
    conditions = "select property_key, note from raw.hand_checks where check_name = 'Condition'"
    for row in warehouse.fetch_dicts(con, conditions):
        facts.setdefault(row["property_key"], {})["condition"] = row["note"]
    if said_file.exists():
        with open(said_file, encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file):
                key = property_key(row["address"], row["city"])
                facts.setdefault(key, {}).update(says_tenants=row["says_tenants"], says_work=row["says_work"])
    return facts


def building(d):
    """One row of the All buildings page. A building with no price at all has no return to show."""
    priced = d["max_offer"] > 0
    return {"address": d["address"], "city": d["city"], "units": d["units"], "asking": d["asking_price"],
            "max_offer": d["max_offer"] if priced else None,
            "below_asking": round(1 - d["offer_to_ask"], 4) if priced else None,
            "verdict": d["verdict"],
            "cash_on_cash": d["cash_on_cash_at_max"] if priced else None,
            "cash_flow": d["cash_flow_at_max"] if priced else None,
            "checks_passed": d["checks_passed"], "days_listed": d["days_listed"],
            "rent_assumed": d["rent_is_assumed"], "rent_controlled": d["is_rent_controlled"],
            "warning": story.upside_warning(d), "minutes": d["minutes_to_midtown"], "link": d["link"]}


def write(ctx):
    with warehouse.connect() as con:
        deals = warehouse.fetch_dicts(con, """
            select d.*, s.cash_flow_at_current_rate, s.current_rate
            from homes_deals as d left join homes_rate_sensitivity as s using (property_key)
            order by d.deal_rank""")
        if ctx["sample"]:
            deals = [{**deal, "link": None} for deal in deals]      # made-up buildings have no page to open
        changes = warehouse.fetch_dicts(con, """
            select d.address, d.city, d.verdict, d.link, d.max_offer, c.previous_price, c.new_price, c.change_pct
            from homes_price_changes as c inner join homes_deals as d using (property_key)
            where c.changed_on = d.run_date order by c.change_pct""")
        if ctx["sample"]:
            changes = [{**change, "link": None} for change in changes]
        checks = {key: [Check(row["check_name"], row["status"], row["note"]) for row in rows] for key, rows in
                  group(warehouse.fetch_dicts(con, "select * from homes_checks order by position")).items()}
        cases = group(warehouse.fetch_dicts(con, "select * from homes_cases order by price_name desc, position"))
        statement = {key: by_line(rows) for key, rows in group(warehouse.fetch_dicts(
            con, "select * from homes_statement order by property_key, position, price_name")).items()}
        facts = building_facts(con, ctx["hand_checked"].with_name("said.csv"))
        estimated = con.execute("select bool_or(loaded_from = 'sample') from rates_weekly").fetchone()[0]
    counts = {v: sum(d["verdict"] == v and not d["decision"] for d in deals) for v in TONES}
    ctx["message"] = build_message(ctx, deals, checks, changes, counts)
    top = [d for d in deals if not d["decision"]][:DEALS]
    # the settings page lists these, so a decision can be made with a click
    listed = [{name: d[name] for name in ("address", "city", "verdict", "decision")} for d in top]
    rules = {**settings.read(settings.ROOT / "dbt" / "dbt_project.yml")["vars"], **ctx["assumptions"]}
    ctx["report"] = report.render("homes.html", ctx["output"] / "homes_brief.html",
                                  top=top, decided=[d for d in deals if d["decision"]],
                                  changes=changes, counts=counts, total=len(deals),
                                  headline=headline(counts), checks=checks,
                                  cases=cases, statement=statement, story=story, rules=rules, facts=facts,
                                  new=sum(d["is_new"] for d in deals), gaps=ctx["gaps"], box=ctx["box"],
                                  run_date=deals[0]["run_date"], rate=deals[0]["current_rate"],
                                  **verdict_rule(),
                                  sample_rates=estimated, sample=ctx["sample"])
    (ctx["output"] / "homes_top.json").write_text(json.dumps(listed), encoding="utf-8")
    everything = [building(d) for d in deals]
    (ctx["output"] / "homes_all.json").write_text(json.dumps(everything), encoding="utf-8")
    return ctx["report"]
