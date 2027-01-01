"""One page on where mortgage rates are and what that means in dollars."""
import logging
import os
from datetime import date, timedelta
from itertools import pairwise

from scout.core import report, warehouse
from scout.core.message import ANSWERS, Card, Check, Message, Section
from scout.rates import loan as my_loan
from scout.rates.fred import CONTEXT, HEADLINE, INDICATORS, LENDING, PAGE, SERIES, TREASURY

log = logging.getLogger("scout")

STALE_AFTER_DAYS = 9        # a new week comes every 7 days, 8 around a holiday
BIG_MOVE = 0.35             # points in a week. Rare enough that a reader should check it
TREASURY_STALE_AFTER_DAYS = 9
LENDING_STALE_AFTER_DAYS = 200  # one survey a quarter, out about a month after its date
PERIODS = {1: "1 week", 4: "4 weeks", 13: "13 weeks", 52: "52 weeks"}
CHANGE = {1: "change_1w", 4: "change_4w", 13: "change_13w", 52: "change_1y"}
PAST_PAYMENT = {1: "monthly_payment_week_ago", 4: "monthly_payment_4w_ago",
                13: "monthly_payment_13w_ago", 52: "monthly_payment_year_ago"}
EXPLAIN_WEEKS = 13          # the summary explains the move over this long
LONGER_CHARTS = [156, 260]  # 3 and 5 years, next to the history_weeks setting

# Chart size, and the plot area inside it. The space around the plot holds the labels.
WIDTH, HEIGHT = 1000, 190
LEFT, RIGHT, TOP, BOTTOM = 84, WIDTH - 12, 16, 150


def chart(history, loan_week=None):
    """Turn (week, rate) rows, oldest first, into what the template needs to draw the line."""
    days = [(week - history[0][0]).days for week, _ in history]
    rates = [rate for _, rate in history]
    low, high = min(rates), max(rates)
    points = [(LEFT + day / (days[-1] or 1) * (RIGHT - LEFT),
               BOTTOM - (rate - low) / ((high - low) or 1) * (BOTTOM - TOP))
              for day, rate in zip(days, rates, strict=True)]
    return {"points": " ".join(f"{x:.1f},{y:.1f}" for x, y in points), "low": low, "high": high,
            "first": history[0][0], "last": history[-1][0], "weeks": round(days[-1] / 7) + 1,
            "width": WIDTH, "height": HEIGHT, "left": LEFT, "right": RIGHT, "top": TOP, "bottom": BOTTOM,
            "hover": [[round(x, 1), round(y, 1), f"{week:%b %d, %Y}", f"{rate:.2f}"]
                      for (x, y), (week, rate) in zip(points, history, strict=True)],
            "loan": next((points[i] for i, (week, _) in enumerate(history) if week == loan_week), None)}


def chart_ranges(every_week, default_weeks, loan_week=None):
    """One chart for each length of time the reader can pick. A length the data cannot fill is left out."""
    ranges = []
    for weeks in sorted({default_weeks, *LONGER_CHARTS}):
        history = [row for row in every_week if row[0] > every_week[-1][0] - timedelta(weeks=weeks)]
        if ranges and len(ranges[-1]["hover"]) == len(history):
            continue
        name = f"{weeks // 52} years" if weeks % 52 == 0 else f"{weeks} weeks"
        ranges.append(chart(history, loan_week) | {"default": weeks == default_weeks, "name": name})
    return ranges


def loan_day(text):
    """The day the person took their mortgage, from SCOUT_LOAN_DATE. Private, so never in a settings file."""
    if not text:
        return None
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        log.warning("rates | SCOUT_LOAN_DATE is not a date like 2020-01-31, so there is no loan marker")
        return None


def monthly(amount, rate_pct, years=30):
    r, months = rate_pct / 1200, years * 12
    return amount / months if not r else amount * r / (1 - (1 + r) ** -months)


def since_loan(day, weeks, amount):
    """The first survey on or after the loan day, against the newest one. None if the data cannot tell."""
    if not day or not weeks or day < weeks[0][0] - timedelta(days=6):
        return None
    then = next(((week, rate) for week, rate in weeks if week >= day), None)
    if not then:
        return None
    now = weeks[-1][1]
    return {"week": then[0], "rate": then[1], "now": now, "change": round(now - then[1], 2),
            "amount": amount, "dollars": monthly(amount, now) - monthly(amount, then[1])}


def your_mortgage(details, day, weeks, today):
    """What your own loan costs now, and what the same balance would cost at today's rate."""
    amount = details.get("amount")
    if not amount or not weeks:
        return None
    years = details.get("years", 30)
    then = next((rate for week, rate in weeks if day and week >= day), None)
    rate = details.get("rate") or then
    if not rate:
        return None
    paid = max(0, (today.year - day.year) * 12 + today.month - day.month) if day else 0
    left = years * 12 - paid
    if left <= 0:
        return None
    payment = monthly(amount, rate, years)
    step = rate / 1200
    balance = amount * (1 + step) ** paid - payment * ((1 + step) ** paid - 1) / step
    now = weeks[-1][1]
    # the same balance over the months that are left, so only the rate differs
    refinanced = monthly(balance, now, left / 12)
    return {"amount": amount, "rate": rate, "survey_rate": then, "years": years, "payment": payment,
            "balance": balance, "now": now, "refinanced": refinanced, "difference": refinanced - payment,
            "paid": paid, "estimated": not details.get("rate")}


def indicators(rows):
    """Rows from rates_indicators -> name, printed value, date and the move in a year."""
    found = {row["series"]: row for row in rows}
    out = []
    for series, (name, kind, _) in INDICATORS.items():
        row = found.get(series)
        if not row:
            continue
        value, before = row["value"], row["value_year_ago"]
        shown = {"dollars": f"${value:,.0f}", "percent": f"{value:.1f}%", "months": f"{value:.1f}"}.get(kind)
        move = None
        if before:
            move = f"{value - before:+.1f} points" if kind == "percent" else f"{value / before - 1:+.1%}"
        out.append({"name": name, "value": shown or f"{value:,.0f}", "as_of": row["observed_on"], "move": move,
                    "page": PAGE.format(series=series)})
    return out


def changes(row):
    """'+0.03 in a week, -0.21 in a year'. A change is left out when the week to compare with is missing."""
    parts = [f"{row[column]:+.2f} {period}" if row[column] else f"no change {period}"
             for column, period in (("change_1w", "in a week"), ("change_1y", "in a year"))
             if row[column] is not None]
    return ", ".join(parts)


def stale_note(latest, today):
    """A sentence when the feed has stopped moving, or None. One late series is enough."""
    oldest = min(row["week_ending"] for row in latest)
    age = (today - oldest).days
    if age <= STALE_AFTER_DAYS:
        return None
    return (f"The newest rate is {age} days old (week ending {oldest:%B %d, %Y}). "
            "FRED may be late, so check before using it.")


def points(value):
    """A change in a rate: '+0.12', '-0.30', 'no change', or 'n/a' when there is no week to compare with."""
    if value is None:
        return "n/a"
    return f"{value:+.2f}" if value else "no change"


def find_gaps(failed, spread, lending, treasury_day, today, sample):
    """One sentence for each thing that is missing or old. An empty list means everything arrived."""
    names = {**SERIES, **CONTEXT}
    gaps = [f"{names[series]}: could not be read this run ({error}), so it is left out."
            for series, error in failed.items()]
    if TREASURY not in failed:
        if not spread:
            gaps.append("10-year Treasury: no yield for the days of the newest survey, so there is no spread.")
        elif not sample and (today - treasury_day).days > TREASURY_STALE_AFTER_DAYS:
            gaps.append(f"10-year Treasury: the newest yield is from {treasury_day:%B %d, %Y}.")
    if LENDING not in failed:
        if not lending:
            gaps.append("Fed survey of apartment lending: no data.")
        elif not sample and (today - lending[0]["survey_date"]).days > LENDING_STALE_AFTER_DAYS:
            newest = lending[0]["survey_date"]
            gaps.append(f"Fed survey of apartment lending: the newest survey is from {newest:%B %Y}.")
    return gaps


def lending_sentence(row):
    share = row["net_pct_tightening"]
    if not share:
        answer = "as many banks tightened as eased standards"
    else:
        answer = f"on balance {abs(share):.1f}% of banks {'tightened' if share > 0 else 'eased'} standards"
    return f"Fed survey, {row['survey_date']:%B %Y}: {answer} for apartment building loans (5 units or more)."


def brief(latest, payments, spread, lending, loan):
    """A few lines of (label, sentence): what changed and what it means. No forecasts."""
    top = latest[0]
    moves = ", ".join(f"{points(top[CHANGE[weeks]])} in {label}" for weeks, label in PERIODS.items())
    lines = [("Rate", f"{SERIES[HEADLINE]} is {top['rate_pct']:.2f}%: {moves}.")]

    pay = next(p for p in payments if p["series"] == HEADLINE and p["loan_amount"] == loan)
    text = f"A {report.money(loan)} loan costs {report.money(pay['monthly_payment'])} a month"
    compared = []
    for weeks in (EXPLAIN_WEEKS, 52):
        before = pay[PAST_PAYMENT[weeks]]
        if before is not None:
            difference = pay["monthly_payment"] - before
            word = "the same as" if not difference else \
                f"{report.money(abs(difference))} {'more' if difference > 0 else 'less'} than"
            compared.append(f"{word} {PERIODS[weeks]} ago")
    lines.append(("In dollars", text + (f", {' and '.join(compared)}" if compared else "") +
                  f". Each quarter point adds about {report.money(pay['quarter_point_costs'])}."))

    lines.append(("Where it sits", f"Higher than in {top['pct_weeks_lower']:.0f}% of weeks since "
                  f"{top['range_from']:%B %Y} (low {top['low_range']:.2f}%, high {top['high_range']:.2f}%)."))

    move = next((row for row in spread if row["weeks"] == EXPLAIN_WEEKS), None)
    if move:
        why = (f"The spread over the 10-year Treasury is {move['spread']:.2f} points "
               f"(average since {move['range_from']:%Y}: {move['spread_avg']:.2f}).")
        if move["rate_change"] is not None:
            why = (f"In {PERIODS[EXPLAIN_WEEKS]} the rate moved {points(move['rate_change'])}: "
                   f"{points(move['treasury_change'])} from the 10-year Treasury, "
                   f"{points(move['spread_change'])} from the spread. " + why)
        lines.append(("Why", why))

    short = next((p for p in payments if p["series"] == "MORTGAGE15US" and p["loan_amount"] == loan), None)
    if short:
        more = report.money(short["monthly_payment"] - pay["monthly_payment"])
        saved = report.money(pay["total_interest"] - short["total_interest"])
        lines.append(("15-year", f"At {short['rate_pct']:.2f}% it costs {more} more a month and "
                      f"{saved} less interest over the whole loan."))
    if lending:
        lines.append(("Apartment loans", lending_sentence(lending[0])))
    return lines


def run_checks(latest, history, stale, gaps_found):

    """Can the numbers be trusted this week?"""
    gaps = sum((after[0] - before[0]).days > STALE_AFTER_DAYS for before, after in pairwise(history))
    weeks = {row["week_ending"] for row in latest}
    moves = [abs(row["change_1w"]) for row in latest if row["change_1w"] is not None]
    biggest = max(moves, default=None)
    return [
        Check("Fresh", "warn" if stale else "pass", stale or "The newest week is in"),
        Check("Same week", "pass" if len(latest) == len(SERIES) and len(weeks) == 1 else "warn",
              f"{len(latest)} of {len(SERIES)} rates, {'same week' if len(weeks) == 1 else 'different weeks'}"),
        Check("No missing weeks", "warn" if gaps else "pass",
              f"{gaps} gap{'s' if gaps != 1 else ''} in the chart" if gaps else "Every week in the chart is there"),
        Check("Normal move", "unknown" if biggest is None else "warn" if biggest > BIG_MOVE else "pass",
              "No week to compare with" if biggest is None else f"Largest change this week: {biggest:.2f} points"),
        Check("All sources", "warn" if gaps_found else "pass",
              f"{len(gaps_found)} missing or old, listed at the top" if gaps_found else "Every series arrived"),
    ]


def build_message(latest, payments, lines, checks, stale, gaps, sample):
    """The weekly note for --notify. What changed comes first."""
    cards = [Card(title=SERIES[row["series"]], subtitle=changes(row), figures=[
        ("This week", f"{row['rate_pct']:.2f}%"), ("4-week average", f"{row['avg_4w']:.2f}%"),
        ("52-week range", f"{row['low_52w']:.2f} to {row['high_52w']:.2f}%")]) for row in latest]
    rows = []
    for row in payments:
        text = f"{report.money(row['monthly_payment'])} a month"
        if row["monthly_payment_year_ago"] is not None:
            difference = row["monthly_payment"] - row["monthly_payment_year_ago"]
            text += f", {report.money(abs(difference))} {'less' if difference < 0 else 'more'} than a year ago"
        rows.append((f"{report.money(row['loan_amount'])} over {row['term_years']} years", text))
    sections = [Section("What changed", rows=lines), Section("Rates", cards=cards), Section("In dollars", rows=rows),
                Section("Checks", rows=[(f"{check.name}: {ANSWERS[check.status]}", check.note) for check in checks])]
    if gaps:
        sections.insert(0, Section("Missing", rows=[(gap, "") for gap in gaps]))
    if stale:
        sections.insert(0, Section("Old data", rows=[(stale, "")]))
    top = latest[0]
    return Message(
        subject=("Sample data: " if sample else "") + f"Mortgage rates, week ending {top['week_ending']:%B %d, %Y}",
        headline=f"{SERIES[top['series']]}: {top['rate_pct']:.2f}%",
        summary=f"Week ending {top['week_ending']:%B %d, %Y}." + (" Sample data, not real rates." if sample else ""),
        sections=sections,
        footer="Sample data, not real rates." if sample
        else f"Sources: Freddie Mac and the Federal Reserve Board, via FRED. {PAGE.format(series=HEADLINE)}")


def write(ctx):
    with warehouse.connect() as con:
        latest = warehouse.fetch_dicts(con, "select * from rates_weekly where is_latest order by series desc")
        payments = warehouse.fetch_dicts(con, """
            select * from rates_payment_impact order by series desc, loan_amount""")
        spread = warehouse.fetch_dicts(con, "select * from rates_spread where is_latest order by weeks")
        lending = warehouse.fetch_dicts(con, "select * from rates_lending order by survey_date desc limit 4")
        markets = indicators(warehouse.fetch_dicts(con, "select * from rates_indicators"))
        treasury_day = con.execute("select max(observed_on) from raw.rate_context where series = ?",
                                   [TREASURY]).fetchone()[0]
        # By date, not by row count, so a missing week does not stretch the chart.
        history = con.execute("""
            select week_ending, rate_pct from rates_weekly
            where series = $1 and week_ending > (select max(week_ending) from rates_weekly where series = $1) - 7 * $2
            order by week_ending""", [HEADLINE, ctx["settings"]["history_weeks"]]).fetchall()

        every_week = con.execute("select week_ending, rate_pct from rates_weekly where series = ? order by 1",
                                 [HEADLINE]).fetchall()

    today = ctx["now"].date()
    # made-up rates have nothing to say about a real loan
    details = {} if ctx["sample"] else my_loan.read()
    day = None if ctx["sample"] else details.get("date") or loan_day(os.environ.get("SCOUT_LOAN_DATE"))
    loan = since_loan(day, every_week, details.get("amount") or ctx["settings"]["loan_amounts"][0])
    mortgage = your_mortgage(details, day, every_week, today)
    stale = None if ctx["sample"] else stale_note(latest, today)
    if stale:
        log.warning("rates | %s", stale)
    gaps = find_gaps(ctx["failed"], spread, lending, treasury_day, today, ctx["sample"])
    for gap in gaps:
        log.warning("rates | %s", gap)
    checks = run_checks(latest, history, stale, gaps)
    lines = brief(latest, payments, spread, lending, ctx["settings"]["loan_amounts"][0])
    headline_payments = [p for p in payments if p["series"] == HEADLINE]
    short = {p["loan_amount"]: p for p in payments if p["series"] == "MORTGAGE15US"}
    ctx["message"] = build_message(latest, headline_payments, lines, checks, stale, gaps, ctx["sample"])
    ctx["report"] = report.render(
        "rates.html", ctx["output"] / "rates.html", latest=latest, names=SERIES, changes=changes, points=points,
        lines=lines, gaps=gaps, periods=PERIODS, change=CHANGE, past=PAST_PAYMENT, payments=headline_payments,
        short=short, spread={row["weeks"]: row for row in spread}, lending=lending, checks=checks,
        charts=chart_ranges(every_week, ctx["settings"]["history_weeks"], loan and loan["week"]), loan=loan,
        mortgage=mortgage, markets=markets, stale=stale, sources={series: PAGE.format(series=series)
                                                    for series in (HEADLINE, TREASURY, LENDING)},
        sample=ctx["sample"])
    return ctx["report"]
