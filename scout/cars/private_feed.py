"""Read a feed file written by your own collector. The format is in docs/cars.md.

Some sites you can read by hand, but a public program should not. Keep that part private and
have it write this file. It can hold whole posts (read like any feed), offers already read
(for example a quote a dealer sent you), what the collector could not check, and its notes.
"""
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scout.cars import extract, feed
from scout.core.settings import SetupError

STALE_AFTER = timedelta(hours=3)
OFFERS_KEPT = timedelta(days=7)      # an older offer is not news
ISO_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?")


@dataclass
class PrivateFeed:
    written_at: datetime
    checked_from: datetime | None = None
    checked_to: datetime | None = None
    gaps: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    posts: list = field(default_factory=list)
    offers: list = field(default_factory=list)       # (Post, LeaseTerms)
    unreadable: list = field(default_factory=list)   # Post

    def coverage_gap(self, now, start):
        """Every reason to doubt "nothing new", or None."""
        gaps = list(self.gaps)
        if now - self.written_at > STALE_AFTER:
            gaps.append(f"the private feed was last written {feed.clock(self.written_at)}, is the collector running?")
        if not self.checked_from:
            gaps.append("the private feed does not say which hours it checked")
        elif self.checked_from > start:
            gaps.append(f"posts between {feed.clock(start)} and {feed.clock(self.checked_from)} were not checked")
        return "; ".join(gaps) or None


def load(path, wanted, now):
    path = Path(path)
    if not path.exists():
        raise SetupError(f"Private feed not found: {path}. Your collector writes it, see docs/cars.md.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        result = PrivateFeed(
            written_at=_time(data["written_at"]), checked_from=_time(data.get("checked_from")),
            checked_to=_time(data.get("checked_to")), gaps=[_readable(g) for g in data.get("gaps", [])],
            notes=[_readable(n) for n in data.get("notes", [])],
            posts=sorted((_post(p, body=feed.to_text(p.get("body", ""))) for p in data.get("posts", [])),
                         key=lambda post: post.posted_at))
        for entry in data.get("offers", []):
            _add_offer(result, entry, wanted, now)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise SetupError(f"{path} is not a private feed: {error!r}") from None
    return result


def _time(text):
    if not text:
        return None
    moment = datetime.fromisoformat(text)
    return moment.astimezone(UTC) if moment.tzinfo else moment.replace(tzinfo=UTC)


def _readable(text):
    """A collector's sentence, with "2026-12-31T21:53:10Z" written the way the rest of the report writes times."""
    def friendly(match):
        try:
            return feed.clock(_time(match[0]))
        except ValueError:
            return match[0]
    return ISO_TIME.sub(friendly, str(text))


def _post(entry, body=""):
    link = entry.get("link") or ""
    return feed.Post(post_id=str(entry["id"]), title=feed.clean_title(str(entry.get("title", ""))), body=body,
                     link=link if link.startswith("https://") else "", posted_at=_time(entry["posted_at"]))


def _add_offer(result, entry, wanted, now):
    """The same limits as for posts. An offer that breaks them goes to a person, never into the score."""
    post = _post(entry)
    model = entry.get("model") or ""
    if now - post.posted_at > OFFERS_KEPT or not extract.mentions(model, wanted):
        return
    values = {name: value for name, value in entry.items()
              if name in extract.LeaseTerms.__annotations__ and value is not None}
    try:
        terms = extract.LeaseTerms(**values)
        for name in ("msrp", "monthly", "due_at_signing", "broker_fee"):
            low, high = extract.LABELS[name][1]
            if not low <= getattr(terms, name) <= high:
                raise ValueError(name)
        if terms.term_months not in extract.LEASE_MONTHS:
            raise ValueError("term_months")
    except (TypeError, ValueError):
        result.unreadable.append(post)
        return
    terms.model = next((name for name in wanted.variants
                        if re.search(extract.car_pattern(name), model, re.I)), wanted.model)
    result.offers.append((post, terms))

