"""Back office: change settings, run a project and open its report, in a browser on your own computer.

It has no login, so it only listens on this computer and refuses requests that come from
another site. Keys are never shown here; the page only says whether one is set.
"""
import csv
import io
import json
import os
import re
import subprocess
import sys
import threading
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, abort, flash, redirect, render_template, request, send_from_directory, url_for

from scout.cars import criteria
from scout.core import settings
from scout.homes import decisions, own_rents
from scout.homes.flow import HAND_CHECKED
from scout.homes.listing import property_key
from scout.homes.report import verdict_rule
from scout.rates import loan
from scout.web import forms

PROJECTS = {
    "homes": {"title": "Real estate", "label": "Buy box", "asks": "What is the most I should pay for this building?",
              "report": "homes_brief.html", "needs": "RENTCAST_API_KEY"},
    "cars": {"title": "Car leases", "asks": "Did a lease worth calling about just get posted?",
             "report": "cars_alert.html", "needs": "SCOUT_CARS_FEED"},
    "rates": {"title": "Mortgage rates", "label": "Weekly report",
              "asks": "What did this week's rate do to the payment?", "report": "rates.html", "needs": None},
}
LOCAL = {"127.0.0.1", "localhost"}
DECIDED = HAND_CHECKED.with_name("decisions.csv")
INBOX = HAND_CHECKED.parent                  # listings saved by hand, one folder per day
CSV_COLUMNS = {"address": "Address", "city": "Town", "units": "Units", "asking": "Asking", "max_offer": "Our max",
               "below_asking": "Below asking %", "verdict": "Verdict", "cash_on_cash": "Cash-on-cash at max %",
               "cash_flow": "Cash flow a month", "checks_passed": "Checks passed", "days_listed": "Days listed",
               "rent": "Rent", "rent_controlled": "Rent controlled", "minutes": "Minutes to Midtown",
               "decision": "Decision", "link": "Link"}


def csv_cell(name, value):
    """How one value reads in a spreadsheet. Text that starts like a formula gets a quote, so it stays text."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if name in ("below_asking", "cash_on_cash") and value is not None:
        return round(100 * value, 1)
    if isinstance(value, str) and (value.lstrip()[:1] in ("=", "+", "-", "@") or value[:1] in ("\t", "\r")):
        return "'" + value
    return value


def has_saved_listings(inbox):
    return any(path.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", path.name) for path in inbox.glob("*"))


def create_app(output="output", configs=settings.CONFIGS, decided_file=DECIDED, inbox=INBOX, loan_file=None):
    app = Flask(__name__, template_folder=settings.ROOT / "scout" / "templates")
    app.secret_key = os.urandom(24)              # only signs the "Saved" message
    output, configs, busy = Path(output).resolve(), Path(configs), threading.Lock()
    inbox = Path(inbox).resolve()
    lease_feed = inbox.parent / "cars" / "lease_feed.json"
    loan_file = Path(loan_file) if loan_file else inbox.parent / "loan.yml"

    def config_files(project):
        return {path.stem: path for path in sorted((configs / project).glob("*.yml"))}

    def find(project, name):
        """Look the name up in a list of real files, so a made-up path can never be opened."""
        return config_files(project).get(name) or abort(404)

    def has_saved(project):
        """Input the person already has on this computer: saved listings, or a private collector's lease feed."""
        if project == "homes":
            return has_saved_listings(inbox)
        return project == "cars" and lease_feed.is_file()

    def last_report(project, folder):
        path = output / folder / PROJECTS[project]["report"]
        return {"url": url_for("show_report", name=f"{folder}/{path.name}".lstrip("/")),
                "message": url_for("show_report", name=f"{folder}/messages/{path.name}".lstrip("/"))
                if (path.parent / "messages" / path.name).exists() else None,
                "made": datetime.fromtimestamp(path.stat().st_mtime)} if path.exists() else None

    @app.before_request
    def only_this_computer():
        if urlsplit(f"//{request.host}").hostname not in LOCAL:
            abort(403)
        if request.method == "POST" and urlsplit(request.headers.get("Origin", "")).netloc != request.host:
            abort(403)

    def card(key):
        """What the overview, a tool page and the settings list know about one project."""
        project = PROJECTS[key]
        return {**project, "key": key, "configs": [
                    {"file": name, "label": settings.read(path).get("name") or project["label"]}
                    for name, path in config_files(key).items()],
                "ready": not project["needs"] or bool(os.environ.get(project["needs"])),
                "saved": has_saved(key),
                "real": last_report(key, ""), "sample": last_report(key, "sample")}

    def report_body(project, folder):
        """The inside of a report, so the app can show it under its own menu. None if there is none."""
        path = output / folder / PROJECTS[project]["report"]
        if not path.is_file():
            return None
        _, found, rest = path.read_text(encoding="utf-8").partition("<main>")
        return rest.rpartition("</main>")[0] if found else None     # our own escaped page

    @app.context_processor
    def menu():
        return {"platform": True}

    @app.get("/")
    def home():
        return redirect(url_for("tool", project="homes"))

    @app.get("/<any(homes, cars, rates):project>")
    def tool(project):
        found = card(project)
        data = request.args.get("data")
        if data not in ("real", "sample"):
            data = "sample" if found["sample"] and not found["real"] else "real"
        body = report_body(project, "sample" if data == "sample" else "")
        if project == "rates" and body and data == "real":
            shown = {k: str(v) for k, v in loan.read(loan_file).items()}
            body = body.replace("<!--loan-form-->", render_template("web/loan_form.html", shown=shown, errors={}))
        return render_template("web/tool.html", card=found, data=data, report=found[data], body=body,
                               choices=decisions.CHOICES)

    @app.get("/how")
    def how_it_works():
        return render_template("web/how.html", rule=verdict_rule())

    @app.get("/help/<any(homes, cars):project>")
    def how_to_connect(project):
        return send_from_directory(settings.ROOT / "docs", f"{project}.md", mimetype="text/plain")

    @app.get("/settings")
    def all_settings():
        return render_template("web/settings_index.html", cards=[card(key) for key in PROJECTS], only=None)

    @app.get("/settings/<any(homes, cars, rates):project>")
    def project_settings(project):
        """The settings of one group in the menu. Real estate has one file, so it opens straight away."""
        if project == "homes":
            return redirect(url_for("edit", project=project, name="buy_box"))
        return render_template("web/settings_index.html", cards=[card(project)], only=project)

    @app.route("/settings/<project>/<name>", methods=["GET", "POST"])
    def edit(project, name):
        path = find(project, name) if project in PROJECTS else abort(404)
        # a car file may leave settings out, so show the defaults the program would use
        values = vars(criteria.load(path)) if project == "cars" else settings.read(path)
        sections, errors = forms.FORMS[project], {}
        if project == "homes" and not os.environ.get(PROJECTS[project]["needs"]):
            sections = forms.without(sections, ("cities", "rentcast."))     # only the listing service reads these
        shown = {f.path: forms.to_text(f, forms.get(values, f.path)) for _, fields in sections for f in fields}
        if request.method == "POST":
            car = values.get("make"), values.get("model")
            errors, shown = forms.apply(sections, values, request.form), request.form
            if not errors:
                if project == "cars" and car != (values["make"], values["model"]):
                    values["name"] = f"{values['make']} {values['model']}"
                settings.write(path, values)
                flash("Saved. The next run uses these settings.")
                return redirect(url_for("edit", project=project, name=name))
        heading = values.get("name", PROJECTS[project]["title"])
        return render_template("web/settings.html", key=project, project=PROJECTS[project], sections=sections,
                               shown=shown, errors=errors, heading=heading, card=card(project)), 422 if errors else 200

    @app.post("/cars/new")
    def add_car():
        make, model = request.form.get("make", "").strip(), request.form.get("model", "").strip()
        name = re.sub(r"[^a-z0-9]+", "_", f"{make} {model}".lower()).strip("_")
        if not make or not model or not name:
            flash("Give both a make and a model.", "error")
            return redirect(url_for("project_settings", project="cars"))
        if name not in config_files("cars"):
            settings.write(configs / "cars" / f"{name}.yml", {
                "name": f"{make} {model}", "make": make, "model": model, "exclude": [], "max_monthly": None,
                "max_effective_pct": 1.0, "standout_pct": 0.78, "min_miles_per_year": 7500, "regions": [],
                "allow_demo": True, "window_minutes": 75})
        return redirect(url_for("edit", project="cars", name=name))

    @app.post("/run/<project>/<name>")
    def run(project, name):
        path = find(project, name) if project in PROJECTS else abort(404)
        sample = request.form.get("data") == "sample"
        saved = request.form.get("data") == "saved"
        if saved and not has_saved(project):
            abort(400)
        command = [sys.executable, "-m", "scout", "--output", str(output / "sample" if sample else output),
                   project, "--config", str(path), *(["--sample"] if sample else []),
                   
                   *((["--input", str(inbox)] if project == "homes" else ["--feed", str(lease_feed)]) if saved else [])]
        if not busy.acquire(blocking=False):     # DuckDB allows one writer at a time
            flash("Another run is still going. Try again when it is done.", "error")
            return redirect(url_for("tool", project=project))
        try:
            done = subprocess.run(command, cwd=settings.ROOT, capture_output=True, text=True, timeout=600, check=False)
        except subprocess.TimeoutExpired:
            flash("The run took more than 10 minutes and was stopped.", "error")
            return redirect(url_for("tool", project=project))
        finally:
            busy.release()
        if done.returncode:
            flash((done.stderr.strip().splitlines() or ["The run failed."])[-1], "error")
            return redirect(url_for("tool", project=project))
        return redirect(url_for("tool", project=project, data="sample" if sample else "real"))

    @app.route("/decisions", methods=["GET", "POST"])
    def decide():
        top_file = output / "homes_top.json"
        top = json.loads(top_file.read_text(encoding="utf-8")) if top_file.exists() else []
        rents_file = decided_file.with_name("rents.csv")
        if request.method == "POST":
            choice = request.form.get("decision", "")
            if choice and choice not in decisions.CHOICES:
                abort(400)
            address, city = request.form.get("address", "").strip(), request.form.get("city", "").strip()
            if not address or not city:
                abort(400)
            rent = None
            if "rent" in request.form:
                text = request.form["rent"].strip().replace(",", "").replace("$", "")
                if text and not (text.isdigit() and 0 < int(text) < 1_000_000):
                    flash("Rent has to be a whole dollar amount a month, like 7500.", "error")
                    return redirect(url_for("decide"))
                rent = int(text) if text else None
                own_rents.save(rents_file, address, city, rent)
            decisions.save(decided_file, address, city, choice, request.form.get("note", "").strip()[:200],
                           date.today().isoformat())
            flash("Saved. The next run uses it." if choice or "rent" in request.form else "Removed.")
            return redirect(url_for("decide"))
        saved = own_rents.read(rents_file)
        rents = {(d["address"], d["city"]): int(saved[key][2]) for d in top
                 if (key := property_key(d["address"], d["city"])) in saved}
        return render_template("web/decisions.html", rents=rents, top=top, decided=decisions.read(decided_file),
                               choices=decisions.CHOICES)

    def buildings(folder):
        """Every building of the last run, with today's decisions on top. None before the first run."""
        path = output / folder / "homes_all.json"
        if not path.is_file():
            return None
        decided = {property_key(d["address"], d["city"]): d for d in decisions.read(decided_file)}
        rows = []
        for row in json.loads(path.read_text(encoding="utf-8")):
            key = property_key(row["address"], row["city"])
            mine = decided.get(key, {}) if not folder else {}      # made-up buildings have no decisions
            rows.append({**row, "key": key, "decision": mine.get("decision", ""), "note": mine.get("note", ""),
                         "rent": "assumed" if row["rent_assumed"] else "posted"})
        return rows

    def which_buildings():
        """Real buildings if there are any, otherwise the sample, unless the address asks for one of them."""
        data = request.values.get("data")
        if data not in ("real", "sample"):
            data = "sample" if not (output / "homes_all.json").is_file() and (
                output / "sample" / "homes_all.json").is_file() else "real"
        return data, buildings("sample" if data == "sample" else "")

    @app.get("/buildings")
    def all_buildings():
        data, rows = which_buildings()
        towns = {}
        for row in rows or []:
            town = towns.setdefault(row["city"], {"name": row["city"], "count": 0, "good": 0})
            town["count"] += 1
            town["good"] += row["verdict"] != "Pass"
        return render_template("web/buildings.html", data=data, rows=rows, choices=decisions.CHOICES,
                               towns=sorted(towns.values(), key=lambda t: (-t["good"], -t["count"], t["name"])))

    @app.post("/buildings/decision")
    def decide_from_table():
        address, city = request.form.get("address", "").strip(), request.form.get("city", "").strip()
        choice = request.form.get("decision", "")
        if not address or not city or (choice and choice not in decisions.CHOICES):
            abort(400)
        # a note sent with it replaces the old one; without one, the note written earlier stays
        key = property_key(address, city)
        note = request.form.get("note", "").strip()[:200] or next(
            (d.get("note", "") for d in decisions.read(decided_file)
             if property_key(d["address"], d["city"]) == key), "")
        rent = request.form.get("rent", "").strip().replace(",", "").replace("$", "")
        if rent:
            if not (rent.isdigit() and 0 < int(rent) < 1_000_000):
                abort(400)
            own_rents.save(decided_file.with_name("rents.csv"), address, city, int(rent))
        decisions.save(decided_file, address, city, choice, note, date.today().isoformat())
        return "", 204

    @app.post("/buildings/csv")
    def download_buildings():
        """The rows the page is showing, in the order it shows them."""
        _, rows = which_buildings()
        by_key = {row["key"]: row for row in rows or []}
        text = io.StringIO()
        writer = csv.writer(text, lineterminator="\n")
        writer.writerow(CSV_COLUMNS.values())
        for key in request.form.get("keys", "").split():
            if row := by_key.get(key):
                writer.writerow([csv_cell(name, row.get(name)) for name in CSV_COLUMNS])
        return app.response_class(text.getvalue(), mimetype="text/csv",
                                  headers={"Content-Disposition": "attachment; filename=buildings.csv"})

    def refresh_rates():
        """Make the rates report again. If it cannot, the page keeps the old one and says so."""
        command = [sys.executable, "-m", "scout", "--output", str(output), "rates"]
        if not busy.acquire(blocking=False):
            flash("Another run is still going. Press Update now when it is done.", "error")
            return
        try:
            failed = subprocess.run(command, cwd=settings.ROOT, capture_output=True, timeout=600,
                                    check=False).returncode
        except subprocess.TimeoutExpired:
            failed = True
        finally:
            busy.release()
        if failed:
            flash("Saved, but the numbers could not be updated. Press Update now to try again.", "error")

    @app.route("/loan", methods=["GET", "POST"])
    def my_loan():
        shown, errors = {k: str(v) for k, v in loan.read(loan_file).items()}, {}
        if request.method == "POST":
            shown = {name: request.form.get(name, "") for name in ("date", "amount", "rate", "years")}
            details, errors = loan.check(shown)
            if not errors:
                loan.save(details, loan_file)
                if (output / PROJECTS["rates"]["report"]).is_file():      # show the new numbers straight away
                    refresh_rates()
                flash("Saved on this computer." if details else "Removed.")
                return redirect(url_for("tool", project="rates", data="real"))
        return render_template("web/loan.html", shown=shown, errors=errors), 422 if errors else 200

    @app.get("/reports/<path:name>")
    def show_report(name):
        if not name.endswith(".html"):           # the same folder holds the sample database
            abort(404)
        if not (output / name).is_file():
            return render_template("web/missing.html"), 404
        return send_from_directory(output, name, max_age=0)

    return app


def serve(port, output):
    print(f"Settings page: http://127.0.0.1:{port}  (Ctrl+C to stop)")
    create_app(output).run(host="127.0.0.1", port=port)
