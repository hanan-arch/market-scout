"""One message, three ways to read it: email, Slack and plain text.

A project's report step builds a Message. The functions here only lay it out, so an email
and a Slack post can never disagree about a number.
"""
from dataclasses import dataclass, field

from scout.core import report

TONES = {"good": "🟢", "warn": "🟡", "bad": "🔴", "plain": "⚪"}
ANSWERS = {"pass": "pass", "warn": "watch", "fail": "fail", "unknown": "not checked"}
SLACK_TEXT = 2900       # Slack refuses a block over 3,000 characters
SLACK_BLOCKS = 50       # and a message over 50 blocks


@dataclass
class Check:
    """One line of a checklist. "unknown" means nobody looked, and is never shown as a pass."""
    name: str
    status: str         # pass, warn, fail, unknown
    note: str


@dataclass
class Card:
    """One deal, or one rate."""
    title: str
    tag: str = ""
    tone: str = "plain"
    subtitle: str = ""
    figures: list = field(default_factory=list)     # (label, value), the numbers to see first
    lines: list = field(default_factory=list)       # (label, text)
    link: str | None = None
    link_text: str = "Open"


@dataclass
class Section:
    title: str
    intro: str = ""
    cards: list = field(default_factory=list)
    rows: list = field(default_factory=list)        # (bold text, the rest)


@dataclass
class Message:
    subject: str
    headline: str
    summary: str
    sections: list
    footer: str


def check_lines(checks, unknown="Not checked"):
    """A checklist in a few lines: what failed, what to watch, what nobody looked at (unless unknown is None)."""
    names = {status: [c.name for c in checks if c.status == status] for status in ("fail", "warn", "unknown")}
    labels = (("fail", "Failed checks"), ("warn", "Watch"), ("unknown", unknown))
    passed = sum(c.status == "pass" for c in checks)
    return [("Checks", f"{passed} of {len(checks)} passed")] + [
        (label, ", ".join(names[status])) for status, label in labels if label and names[status]]


def to_text(message):
    parts = [message.headline, message.summary]
    for section in message.sections:
        parts += ["", section.title.upper(), *([section.intro] if section.intro else [])]
        for card in section.cards:
            parts += ["", f"{card.title} [{card.tag}]" if card.tag else card.title]
            parts += [card.subtitle] if card.subtitle else []
            parts += [" | ".join(f"{label} {value}" for label, value in card.figures)] if card.figures else []
            parts += [f"{label}: {text}" for label, text in card.lines]
            parts += [card.link] if card.link else []
        parts += [f"- {bold}: {rest}" if rest else f"- {bold}" for bold, rest in section.rows]
    return "\n".join([*parts, "", message.footer])


def to_email(message):
    return report.build("email.html", message=message)


def _slack_safe(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _slack_section(text):
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


def _slack_card(card):
    title = f"*{_slack_safe(card.title)}*"
    if card.link and card.link.startswith("https://"):
        title = f"*<{_slack_safe(card.link).replace('|', '%7C')}|{_slack_safe(card.title)}>*"
    lines = [title + (f"   {TONES[card.tone]} {_slack_safe(card.tag)}" if card.tag else "")]
    lines += [_slack_safe(card.subtitle)] if card.subtitle else []
    figures = [f"{_slack_safe(label)} *{_slack_safe(value)}*" for label, value in card.figures]
    lines += ["   ".join(figures)] if figures else []
    lines += [f"*{_slack_safe(label)}:* {_slack_safe(text)}" for label, text in card.lines]
    return lines


def _in_pieces(lines):
    """Join lines into texts short enough for Slack. Lines are never cut, unless one alone is too long."""
    pieces, current = [], ""
    for line in (line[:SLACK_TEXT] for line in lines):
        if current and len(current) + len(line) + 1 > SLACK_TEXT:
            pieces.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    return [*pieces, current] if current else pieces


def to_slack(message):
    """The body of a Slack webhook post. "text" is what a phone shows in the notification."""
    blocks = [{"type": "header", "text": {"type": "plain_text", "text": message.headline[:150]}},
              _slack_section(_slack_safe(message.summary)[:SLACK_TEXT])]
    for section in message.sections:
        blocks.append({"type": "divider"})
        heading = [f"*{_slack_safe(section.title)}*", *([_slack_safe(section.intro)] if section.intro else [])]
        blocks += [_slack_section(piece) for piece in _in_pieces(heading)]
        for card in section.cards:
            blocks += [_slack_section(piece) for piece in _in_pieces(_slack_card(card))]
        rows = [f"• *{_slack_safe(bold)}*" + (f"  {_slack_safe(rest)}" if rest else "") for bold, rest in section.rows]
        blocks += [_slack_section(piece) for piece in _in_pieces(rows)]
    if len(blocks) >= SLACK_BLOCKS:
        blocks = [*blocks[:SLACK_BLOCKS - 2], _slack_section("The rest did not fit in Slack. It is in the report.")]
    footer = {"type": "mrkdwn", "text": _slack_safe(message.footer)[:SLACK_TEXT]}
    blocks.append({"type": "context", "elements": [footer]})
    return {"text": _slack_safe(message.subject), "blocks": blocks}
