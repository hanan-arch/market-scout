import logging
import os

import pytest

from scout.__main__ import parser
from scout.core import flow, notify, settings, warehouse
from scout.core.http import PoliteClient, SourceRefused
from scout.core.message import Card, Message, Section, to_email, to_slack, to_text
from scout.core.report import money

# --- http client ---------------------------------------------------------------------------------


class Reply:
    def __init__(self, status_code=200, text=""):
        self.status_code, self.text = status_code, text

    def raise_for_status(self):
        pass


class Site:
    """Stands in for requests.Session."""
    def __init__(self, robots, page):
        self.robots, self.page, self.calls = robots, page, []

    def get(self, url, **_):
        self.calls.append(url)
        return self.robots if url.endswith("robots.txt") else self.page


def client(robots, page, sleep=lambda _: None):
    return PoliteClient(session=Site(robots, page), sleep=sleep)


def test_robots_txt_is_obeyed():
    web = client(Reply(text="User-agent: *\nDisallow: /private"), Reply(text="ok"))
    assert web.text("https://example.com/public") == "ok"
    with pytest.raises(SourceRefused):
        web.text("https://example.com/private/page")
    assert "https://example.com/private/page" not in web.session.calls


def test_a_block_is_final_and_not_retried():
    web = client(Reply(404), Reply(403))
    with pytest.raises(SourceRefused):
        web.text("https://example.com/page")
    assert web.session.calls.count("https://example.com/page") == 1


@pytest.mark.parametrize("status", [403, 503])
def test_when_robots_txt_cannot_be_read_we_stay_out(status):
    web = client(Reply(status), Reply(text="ok"))
    with pytest.raises(SourceRefused):
        web.text("https://example.com/page")
    assert web.session.calls == ["https://example.com/robots.txt"]


def test_calls_to_one_site_are_spaced_out():
    waits = []
    client(Reply(404), Reply(text="ok"), sleep=waits.append).text("https://example.com/page")
    assert len(waits) == 1 and 1 < waits[0] <= 2


# --- warehouse -----------------------------------------------------------------------------------

SCHEMA = {"day": "varchar", "price": "integer"}


def test_reloading_a_day_replaces_only_that_day():
    with warehouse.connect() as con:
        for rows in ([("mon", 1), ("mon", 2), ("tue", 3)], [("mon", 9)]):
            warehouse.replace_rows(con, "raw.t", SCHEMA, [{"day": d, "price": p} for d, p in rows], keys=["day"])
        assert con.execute("select day, price from raw.t order by day").fetchall() == [("mon", 9), ("tue", 3)]


def test_a_failed_load_keeps_the_old_rows():
    with warehouse.connect() as con:
        warehouse.replace_rows(con, "raw.t", SCHEMA, [{"day": "mon", "price": 1}], keys=["day"])
        with pytest.raises(Exception, match="(?i)convert"):
            warehouse.replace_rows(con, "raw.t", SCHEMA, [{"day": "mon", "price": "not a price"}], keys=["day"])
        assert con.execute("select * from raw.t").fetchall() == [("mon", 1)]


# --- settings and keys ---------------------------------------------------------------------------


@pytest.fixture
def clean_env(monkeypatch):
    """A private copy of the environment, because load_env writes to it."""
    monkeypatch.setattr(os, "environ", dict(os.environ))
    return os.environ


def test_env_file_is_read_and_a_variable_already_set_wins(tmp_path, clean_env):
    clean_env["SCOUT_T_SET"] = "from the server"
    file = tmp_path / ".env"
    file.write_text("# SCOUT_T_NOTE=no\n\nSCOUT_T_KEY = 'a=b'\nSCOUT_T_EMPTY=\nSCOUT_T_SET=from the file\n")
    settings.load_env(file)
    assert clean_env["SCOUT_T_KEY"] == "a=b"
    assert clean_env["SCOUT_T_SET"] == "from the server"
    assert "SCOUT_T_EMPTY" not in clean_env and not any("SCOUT_T_NOTE" in name for name in clean_env)


def test_a_missing_env_file_is_fine(tmp_path, clean_env):
    before = dict(clean_env)
    settings.load_env(tmp_path / ".env")
    assert clean_env == before


def test_a_missing_key_says_which_one_and_why(clean_env):
    with pytest.raises(settings.SetupError, match="SCOUT_T_KEY is missing. Needed for the test"):
        settings.require_key("SCOUT_T_KEY", "Needed for the test")
    clean_env["SCOUT_T_KEY"] = "abc"
    assert settings.require_key("SCOUT_T_KEY", "Needed for the test") == "abc"


def test_settings_survive_a_write_and_a_read(tmp_path):
    path = tmp_path / "s.yml"
    values = {"model": "X5", "regions": ["NJ", "NY"], "max": 700}
    settings.write(path, values)
    assert settings.read(path) == values
    assert [p.name for p in tmp_path.iterdir()] == ["s.yml"]      # no draft left behind


def test_a_missing_settings_file_is_a_setup_error(tmp_path):
    with pytest.raises(settings.SetupError, match="not found"):
        settings.read(tmp_path / "nope.yml")


# --- notify --------------------------------------------------------------------------------------

HOOK = "https://hooks.example.com/secret-hook"


NOTE = Message("Subject <1>", "Headline", "Summary", footer="Footer", sections=[
    Section("Deals", cards=[Card("1 Example Ave", tag="Pursue", tone="good", figures=[("Asking", "$500,000")],
                                 lines=[("For", "rent < market & rising")], link="https://example.com/1")],
            rows=[("Next", "2 Example Ave")])])


def test_notify_is_off_unless_asked_for(monkeypatch, tmp_path):
    def never(*_):
        raise AssertionError("sent without being asked")
    monkeypatch.setattr(notify, "CHANNELS", {"slack": never, "email": never})
    for command in ("rates", "homes", "cars"):
        assert parser().parse_args([command]).notify is None
    report = str(tmp_path / "r.html")
    assert notify.send(None, {"message": NOTE, "report": report}).startswith("not sent, preview in")
    assert "1 Example Ave" in (tmp_path / "messages" / "r.html").read_text(encoding="utf-8")
    assert notify.send("slack", {"message": None, "report": report}) == "nothing to say"
    assert not (tmp_path / "messages" / "r.html").exists()             # an old message must not look new


def test_send_passes_the_message_and_the_report_to_the_channel(monkeypatch, tmp_path):
    sent = []
    monkeypatch.setattr(notify, "CHANNELS", {"slack": lambda *args: sent.append(args)})
    notify.send("slack", {"message": NOTE, "report": tmp_path / "r.html"})
    assert sent == [(NOTE, tmp_path / "r.html")]


def test_slack_gets_the_message_without_the_secret(clean_env, caplog):
    clean_env["SLACK_WEBHOOK_URL"] = HOOK
    calls = []

    def post(url, json, timeout):
        calls.append((url, json))
        return Reply()

    with caplog.at_level(logging.DEBUG):
        notify.slack(NOTE, "r.html", post=post)
    assert calls == [(HOOK, to_slack(NOTE))]
    assert "secret" not in caplog.text


def test_slack_without_a_webhook_is_a_setup_error(clean_env):
    clean_env.pop("SLACK_WEBHOOK_URL", None)
    with pytest.raises(settings.SetupError, match="SLACK_WEBHOOK_URL"):
        notify.slack(NOTE, "r.html", post=None)


def test_every_format_says_the_same_and_text_cannot_become_markup():
    for made in (to_text(NOTE), to_email(NOTE), str(to_slack(NOTE))):
        for part in ("Headline", "Summary", "1 Example Ave", "Pursue", "$500,000", "Next", "Footer"):
            assert part in made
    assert "rent &lt; market &amp; rising" in to_email(NOTE) and "rent &lt; market &amp; rising" in str(to_slack(NOTE))


def test_a_long_message_stays_inside_the_limits_of_slack():
    rows = [(f"Row {n}", "x" * 200) for n in range(900)]
    blocks = to_slack(Message("S", "H" * 300, "Sum", [Section("Many", rows=rows)], "F"))["blocks"]
    assert len(blocks) <= 50 and "did not fit" in str(blocks[-2])
    assert all(len(block["text"]["text"]) <= 3000 for block in blocks if "text" in block)
    assert len(blocks[0]["text"]["text"]) == 150


class MailServer:
    """Stands in for smtplib.SMTP and writes down what happens, in order."""
    def __init__(self, host, port, timeout):
        self.steps, self.message = [("connect", host, port)], None
        MailServer.last = self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def starttls(self, **_):
        self.steps.append("starttls")

    def login(self, user, password):
        self.steps.append(("login", user, password))

    def send_message(self, message):
        self.steps.append("send")
        self.message = message


def test_email_encrypts_before_login_and_never_contains_the_password(tmp_path, clean_env):
    clean_env.update(SMTP_HOST="mail.example.com", SMTP_PORT="2525", SMTP_USER="me@example.com",
                     SMTP_PASSWORD="secret-password", EMAIL_TO="you@example.com")
    page = tmp_path / "r.html"
    page.write_text("<h1>Full report</h1>", encoding="utf-8")
    notify.email(NOTE, page, connect=MailServer)
    server = MailServer.last
    assert server.steps == [("connect", "mail.example.com", 2525), "starttls",
                            ("login", "me@example.com", "secret-password"), "send"]
    assert (server.message["Subject"], server.message["To"]) == ("Subject <1>", "you@example.com")
    text = server.message.as_string()
    assert "secret-password" not in text
    assert [part.get_filename() for part in server.message.iter_attachments()] == ["r.html"]
    assert "Headline" in server.message.get_body(("plain",)).get_content()


# --- mistakes that were possible once ------------------------------------------------------------

def test_a_failed_slack_post_never_shows_the_secret_address(clean_env, monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.example.com/secret")
    with pytest.raises(settings.SetupError) as error:
        notify.slack(NOTE, "report.html", post=lambda *a, **k: Reply(404))
    assert "secret" not in str(error.value)


def test_a_redirect_has_to_obey_the_new_sites_robots_txt():
    class Moved(Site):
        def get(self, url, **_):
            self.calls.append(url)
            if url == "https://a.example/page":
                reply = Reply(302)
                reply.headers = {"Location": "https://b.example/page"}
                return reply
            return Reply(text="User-agent: *\nDisallow: /") if url == "https://b.example/robots.txt" else Reply(404)

    web = PoliteClient(session=Moved(None, None), sleep=lambda _: None)
    with pytest.raises(SourceRefused):
        web.text("https://a.example/page")
    assert "https://b.example/page" not in web.session.calls


@pytest.mark.parametrize("text", ["a: [1", "just words", ""])
def test_a_broken_settings_file_is_explained(tmp_path, text):
    path = tmp_path / "broken.yml"
    path.write_text(text)
    with pytest.raises(settings.SetupError):
        settings.read(path)


def test_env_value_can_have_a_comment_after_it(tmp_path, clean_env, monkeypatch):
    monkeypatch.delenv("SMTP_PORT", raising=False)
    (tmp_path / ".env").write_text("SMTP_PORT=2525  # test server\n")
    settings.load_env(tmp_path / ".env")
    assert os.environ.pop("SMTP_PORT") == "2525"


def test_a_few_cents_below_zero_is_not_shown_as_minus_zero():
    assert money(-0.4) == "$0" and money(-12.6) == "-$13"


def test_a_silent_dbt_failure_says_where_to_look(monkeypatch):
    monkeypatch.setenv("DBT_TARGET_PATH", "/dev/null/target")
    monkeypatch.setenv("DBT_LOG_PATH", "/dev/null/logs")
    with pytest.raises(RuntimeError, match="DBT_LOG_PATH"):
        flow.dbt_build("path:models/rates")
