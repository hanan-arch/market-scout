"""Send what a run found, by Slack or email. Off unless --notify is given.

Every run also saves the message in output/messages/, so you can read it before you ever send one.
"""
import os
import smtplib
import ssl
import subprocess
from email.message import EmailMessage
from pathlib import Path

import requests

from scout.core.message import to_email, to_slack, to_text
from scout.core.settings import SetupError, require_key


def slack(message, report_path, post=requests.post):
    url = require_key("SLACK_WEBHOOK_URL", "--notify slack posts to a Slack incoming webhook")
    response = post(url, json=to_slack(message), timeout=20)
    if response.status_code != 200:      # the address is a secret, so it must not end up in an error message
        raise SetupError(f"Slack refused the message (status {response.status_code}). Check SLACK_WEBHOOK_URL.")


def email(message, report_path, connect=smtplib.SMTP):
    """The brief is the email. The full report goes along as an attachment."""
    why = "--notify email sends through your own mail server"
    host, sender, to = (require_key(name, why) for name in ("SMTP_HOST", "SMTP_USER", "EMAIL_TO"))
    password = require_key("SMTP_PASSWORD", why)
    mail = EmailMessage()
    mail["Subject"], mail["From"], mail["To"] = message.subject, sender, to
    mail.set_content(to_text(message))
    mail.add_alternative(to_email(message), subtype="html")
    full = Path(report_path)
    mail.add_attachment(full.read_text(encoding="utf-8"), subtype="html", filename=full.name)
    with connect(host, int(os.environ.get("SMTP_PORT") or 587), timeout=30) as server:
        server.starttls(context=ssl.create_default_context())     # checks the certificate
        server.login(sender, password)
        server.send_message(mail)


def mac(message, report_path, run=subprocess.run):
    """A notification on this Mac, for a run on your own computer. The report holds the details."""
    script = "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run"
    run(["osascript", "-e", script, message.headline, message.subject], check=True)    # text is never code


CHANNELS = {"slack": slack, "email": email, "mac": mac}


def preview_path(report_path):
    return Path(report_path).parent / "messages" / Path(report_path).name


def save_preview(message, report_path):
    """Write the email and the text version next to the report. With nothing to say, clear the old ones."""
    page = preview_path(report_path)
    if not message:
        page.unlink(missing_ok=True)
        page.with_suffix(".txt").unlink(missing_ok=True)
        return
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(to_email(message), encoding="utf-8")
    page.with_suffix(".txt").write_text(f"{message.subject}\n\n{to_text(message)}\n", encoding="utf-8")


def send(channel, ctx):
    """Each project's report step leaves ctx["message"]: a Message, or None for nothing to say.

    A project that must know its message went out also leaves ctx["after_send"]. A failed send never calls it.
    """
    note = _deliver(channel, ctx)
    ctx.get("after_send", lambda: None)()
    return note


def _deliver(channel, ctx):
    save_preview(ctx["message"], ctx["report"])
    if not ctx["message"]:
        return "nothing to say"
    if not channel:
        return f"not sent, preview in {preview_path(ctx['report'])}"
    CHANNELS[channel](ctx["message"], ctx["report"])
    return f"sent by {channel}"
