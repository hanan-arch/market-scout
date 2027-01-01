"""Read a forum RSS feed, and be honest about what it did not cover."""
import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

EMOJI_CODE = re.compile(r"(?<!\d):(?:[a-z0-9_+-]*[a-z][a-z0-9_+-]*|[+-]1):")     # ":necktie:", never "10:30:00"


def clean_title(title):
    """Forums write emojis as codes, which only make a title harder to read."""
    return " ".join(EMOJI_CODE.sub(" ", title).split())


@dataclass
class Post:
    post_id: str
    title: str
    body: str
    link: str
    posted_at: datetime


def to_text(markup):
    """HTML to plain text. Keeps line breaks, and drops quoted replies: those numbers are someone else's."""
    markup = re.sub(r"<(aside|blockquote)\b.*?</\1>", " ", markup, flags=re.S | re.I)
    markup = re.sub(r"<br\s*/?>|</(?:p|li|tr|div|h\d)>", "\n", markup, flags=re.I)
    lines = html.unescape(re.sub(r"<[^>]+>", " ", markup)).splitlines()
    return "\n".join(" ".join(line.split()) for line in lines if line.strip())


def parse(xml_text):
    posts = []
    for item in ET.fromstring(xml_text).iter("item"):
        link = item.findtext("link") or ""      # shown as a link, so nothing but a web address may pass
        posts.append(Post(
            post_id=item.findtext("guid"), title=clean_title(item.findtext("title") or ""),
            body=to_text(item.findtext("description") or ""), link=link if link.startswith("https://") else "",
            posted_at=parsedate_to_datetime(item.findtext("pubDate"))))
    return sorted(posts, key=lambda post: post.posted_at)


def clock(moment):
    """With the day, because a run can look back further than today."""
    return f"{moment:%b %d, %H:%M} UTC"


def window_start(now, window_minutes, read_until=None):
    """Where to start reading: the usual window, or where the last finished run stopped if that is longer ago."""
    usual = now - timedelta(minutes=window_minutes)
    return min(usual, read_until) if read_until else usual


def coverage_gap(posts, now, start, stale_after=timedelta(hours=3)):
    """Return why the time since `start` is not fully covered, or None.

    A feed only holds the latest few dozen posts. If the oldest one is newer than
    our start, we missed something. If the newest one is hours old, the feed is
    probably cached. Both must be reported: "nothing new" has to mean exactly that.
    """
    if not posts:
        return "the feed was empty"
    gaps = []
    if now - posts[-1].posted_at > stale_after:
        gaps.append(f"the feed looks stale, newest post is from {clock(posts[-1].posted_at)}")
    if posts[0].posted_at > start:
        gaps.append(f"posts between {clock(start)} and {clock(posts[0].posted_at)} were not in the feed")
    return "; ".join(gaps) or None


def in_window(posts, now, start):
    return [post for post in posts if start <= post.posted_at <= now]
