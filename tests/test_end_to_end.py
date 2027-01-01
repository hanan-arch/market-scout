import os

import duckdb

from scout.__main__ import SAMPLE_FEED, SAMPLE_NOW, main


def test_demo_builds_every_report_and_the_agent_remembers(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOUT_DB", "")        # demo sets its own; restored after the test
    out = tmp_path / "out"
    main(["--output", str(out), "demo"])
    assert {p.name for p in out.glob("*.html")} == {"homes_brief.html", "cars_alert.html", "rates.html"}
    assert "3 new Mercedes GLE 350 deals" in (out / "cars_alert.html").read_text()

    assert {p.name for p in (out / "messages").glob("*.html")} == {"homes_brief.html", "cars_alert.html", "rates.html"}
    for page in [*out.glob("*.html"), *(out / "messages").iterdir()]:
        assert "example.com" not in page.read_text(encoding="utf-8")        # a made-up listing has no page to open
    with duckdb.connect(os.environ["SCOUT_DB"]) as con:
        assert con.execute("select count(*) from homes_deals where max_offer > asking_price").fetchone()[0] == 0
        assert con.execute("select count(*) from homes_deals where listed_on_sites like '%,%'").fetchone()[0] > 0
        # a failed check done by hand holds a deal that the numbers like
        assert con.execute("""select verdict_on_numbers, verdict from homes_deals
            where address = '765 Fictional Pl'""").fetchone() == ("Pursue", "Low offer")

    # Same posts an hour later: nothing new, so no second alert.
    main(["--output", str(out), "cars", "--feed", SAMPLE_FEED, "--now", SAMPLE_NOW])
    assert "Nothing new" in (out / "cars_alert.html").read_text()

    # The second car still has its own deals in the same posts.
    main(["--output", str(out), "cars", "--config", "configs/cars/examples/gle_450.yml", "--feed", SAMPLE_FEED,
          "--now", SAMPLE_NOW])
    assert "4 new Mercedes GLE 450 deals" in (out / "cars_alert.html").read_text()
