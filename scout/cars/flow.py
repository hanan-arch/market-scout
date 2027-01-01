"""Car-finding agent: read -> check coverage -> extract -> score -> remember -> report.

It runs on a schedule, knows what it has already shown you, and only speaks up for
a deal that fits the criteria or for a gap in what it could see.
"""
import logging
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from scout.cars import claude, extract, facts, feed, private_feed, report, score
from scout.cars import criteria as criteria_module
from scout.core import flow, warehouse
from scout.core.http import PoliteClient

log = logging.getLogger("scout")

RAW_SCHEMA = {
    "search_name": "varchar", "post_id": "varchar", "title": "varchar", "link": "varchar",
    "posted_at": "timestamp", "msrp": "double", "monthly": "double", "term_months": "integer",
    "due_at_signing": "double", "broker_fee": "double", "miles_per_year": "integer",
    "region": "varchar", "is_demo": "boolean", "tax_included": "boolean", "effective_monthly": "double",
    "effective_pct": "double", "verdict": "varchar", "reason": "varchar", "first_seen_at": "timestamp",
    "color": "varchar", "incentives": "varchar", "shown_at": "timestamp",
    "model": "varchar", "msrp_estimated": "boolean", "odometer_miles": "integer", "discount_pct": "double",
    "notes": "varchar",
}
READS_SCHEMA = {"search_name": "varchar", "read_until": "timestamp"}     # how far each search has read its feed
TERMS = list(extract.LeaseTerms.__annotations__)
OFFER_KEY = ["search_name", "post_id", "msrp", "monthly", "term_months", "due_at_signing"]


def read(ctx):
    source = ctx["feed"]
    ctx["private"] = None
    if source.endswith(".json"):                                 # written by your own collector, see docs
        ctx["private"] = private_feed.load(source, ctx["criteria"], ctx["now"])
        ctx["posts"] = ctx["private"].posts
        return f"{len(ctx['posts'])} posts and {len(ctx['private'].offers)} offers from a private feed"
    if source.startswith("https://"):
        text = ctx["client"].text(source)
    else:
        text = Path(source).read_text(encoding="utf-8")
    ctx["posts"] = feed.parse(text)
    if ctx["sample"]:
        ctx["posts"] = [replace(post, link="") for post in ctx["posts"]]      # made-up posts have no page to open
    return f"{len(ctx['posts'])} posts"


def check_coverage(ctx):
    last = last_read(ctx["criteria"].name)
    start = ctx["start"] = feed.window_start(ctx["now"], ctx["criteria"].window_minutes, last)
    if ctx["private"]:
        ctx["gap"] = ctx["private"].coverage_gap(ctx["now"], start)
        newest = [min(ctx["now"], ctx["private"].checked_to)] if ctx["private"].checked_to else []
    else:
        ctx["gap"] = feed.coverage_gap(ctx["posts"], ctx["now"], start)
        # We have read as far as the newest post, not as far as the clock: a cached feed can be hours behind.
        newest = [min(ctx["now"], post.posted_at) for post in ctx["posts"][-1:]]
    ctx["read_until"] = max([*newest, *([last] if last else [])], default=None)
    ctx["posts"] = feed.in_window(ctx["posts"], ctx["now"], start)
    if ctx["gap"]:
        log.warning("cars | gap: %s", ctx["gap"])
    return f"{len(ctx['posts'])} since {feed.clock(start)}"


def last_read(search_name):
    """The newest post the last finished run had seen, or None on the first run."""
    with warehouse.connect() as con:
        warehouse.replace_rows(con, "raw.feed_reads", READS_SCHEMA, [], keys=["search_name"])
        row = con.execute("select read_until from raw.feed_reads where search_name = ?", [search_name]).fetchone()
    return row[0].replace(tzinfo=UTC) if row else None


def extract_and_score(ctx):
    """Sort every post that names the car into exactly one place, so nothing disappears quietly."""
    ctx["offers"], ctx["unreadable"], ctx["transfers"], ctx["sold"], ctx["cheap"] = [], [], [], [], []
    if private := ctx["private"]:
        ctx["offers"] = [_to_row(post, terms, ctx) for post, terms in private.offers]
        ctx["unreadable"] = list(private.unreadable)
    for post in ctx["posts"]:
        text = f"{post.title}\n{post.body}"
        ctx["cheap"] += _cheap_variants(post, ctx["criteria"])
        if not extract.mentions(text, ctx["criteria"]) or not extract.has_numbers(text):
            continue
        if extract.all_sold(post.title, post.body, ctx["criteria"]):
            ctx["sold"].append(post)
        elif extract.is_transfer(text):
            ctx["transfers"].append(post)
        elif offers := ctx["extractor"](post.title, post.body, ctx["criteria"]):
            ctx["offers"] += [_to_row(post, terms, ctx) for terms in offers]
        else:
            ctx["unreadable"].append(post)
    return (f"{len(ctx['offers'])} offers read, {len(ctx['unreadable'])} need a human look, "
            f"{len(ctx['transfers'])} transfers, {len(ctx['sold'])} sold")


def _cheap_variants(post, criteria):
    """A version you are not hunting (a coupe, say) gets one line, and only at the standout level."""
    lines = []
    for name in criteria.cheap_variants:
        other = replace(criteria, model=name, variants=[], cheap_variants=[],
                        exclude=[skip for skip in criteria.exclude if skip.lower() != name.lower()])
        lines += [(f"{name}: {score.effective_pct(terms):.2f}% of MSRP, "
                   f"${score.effective_monthly(terms):,.0f} a month all-in", post.link or post.title)
                  for terms in extract.read_offers(post.title, post.body, other)
                  if score.effective_pct(terms) <= criteria.standout_pct]
    return lines


def _to_row(post, terms, ctx):
    return {
        "search_name": ctx["criteria"].name, "post_id": post.post_id, "title": post.title,
        "link": post.link, "posted_at": post.posted_at.astimezone(UTC).replace(tzinfo=None),
        "first_seen_at": ctx["now"].replace(tzinfo=None), **vars(terms), **_scored(terms, ctx["criteria"])}


def _scored(terms, criteria):
    verdict, reason = score.judge(terms, criteria)
    return {"effective_monthly": score.effective_monthly(terms), "effective_pct": score.effective_pct(terms),
            "verdict": verdict, "reason": reason, "checks": score.checks(terms, criteria),
            "compared": score.against_benchmark(terms, criteria)}


def remember(ctx):
    """Save the offers we have not seen, then report every one that was never shown.

    That includes offers an earlier run saved but could not send. By now they may have left the feed,
    so they come from the database, and are checked against today's criteria.
    """
    name = ctx["criteria"].name
    with warehouse.connect() as con:
        warehouse.replace_rows(con, "raw.lease_offers", RAW_SCHEMA, [], keys=["post_id"])
        # The price is part of the key: a dealer who edits their post to a new price makes a new offer
        seen = set(con.execute(f"select {', '.join(OFFER_KEY)} from raw.lease_offers").fetchall())
        fresh = [offer for offer in ctx["offers"] if tuple(offer[key] for key in OFFER_KEY) not in seen]
        warehouse.replace_rows(con, "raw.lease_offers", RAW_SCHEMA, fresh, keys=OFFER_KEY)
        waiting = warehouse.fetch_dicts(
            con, "select * from raw.lease_offers where search_name = ? and shown_at is null order by rowid", [name])
    ctx["new"] = [{**row, **_scored(extract.LeaseTerms(**{field: row[field] for field in TERMS
                                                              if row[field] is not None}), ctx["criteria"])}
                  for row in waiting]
    ctx["alerts"] = sorted((o for o in ctx["new"] if o["verdict"] != "skip"),
                           key=lambda offer: offer["effective_pct"])
    ctx["after_send"] = lambda: finish(ctx)
    left_over = len(waiting) - len(fresh)
    return (f"{len(fresh)} new, {len(ctx['alerts'])} worth an alert"
            + (f", {left_over} left from a run that did not finish" if left_over else ""))


def finish(ctx):
    """Runs last, after the message went out. If anything failed before this, the next run tries again
    with the same deals, and looks back to the same point."""
    with warehouse.connect() as con:
        for post_id in {offer["post_id"] for offer in ctx["new"]}:
            con.execute("update raw.lease_offers set shown_at = ? where search_name = ? and post_id = ?",
                        [ctx["now"].replace(tzinfo=None), ctx["criteria"].name, post_id])
        if ctx["read_until"]:
            warehouse.replace_rows(con, "raw.feed_reads", READS_SCHEMA, keys=["search_name"], rows=[
                {"search_name": ctx["criteria"].name,
                 "read_until": ctx["read_until"].astimezone(UTC).replace(tzinfo=None)}])


def model(ctx):
    return flow.dbt_build("path:models/cars")


def run(config_path, feed_source, output_dir, now=None, sample=False, use_claude=False, client=None, **overrides):
    wanted = criteria_module.load(config_path, **overrides)
    ctx = {"criteria": wanted, "feed": feed_source, "sample": sample, "output": Path(output_dir),
           "now": now or datetime.now(UTC), "client": client or PoliteClient(),
           "extractor": claude.ClaudeExtractor() if use_claude else extract.read_offers}
    steps = [("read", read), ("coverage", check_coverage), ("score", extract_and_score),
             ("remember", remember), ("model", model), ("facts", facts.collect), ("report", report.write)]
    return flow.run_steps("cars", steps, ctx)
