"""Command line.

  python -m scout rates                                  real mortgage rates from FRED
  python -m scout homes                                  real listings (needs RENTCAST_API_KEY)
  python -m scout homes --input inbox/homes              listings you saved yourself
  python -m scout cars --feed posts.rss                  a forum feed, as a file or an https address
  python -m scout cars --config configs/cars/examples/bmw_x5.yml  a different car
  python -m scout web                                    change the settings in a browser
  python -m scout demo                                   everything, offline, on invented data

Add --sample to rates, homes or cars to run that one on invented data.
"""
import argparse
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import requests

from scout.cars import flow as cars
from scout.core import notify
from scout.core.http import SourceRefused
from scout.core.settings import SetupError, load_env
from scout.homes import flow as homes
from scout.rates import flow as rates

SAMPLE_FEED = "sample_data/cars/forum_posts.rss"
SAMPLE_NOW = "2026-12-30T15:00:00"


def parser():
    top = argparse.ArgumentParser(prog="scout", description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    top.add_argument("--output", default="output")
    commands = top.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run all three on invented data")
    web = commands.add_parser("web", help="settings and reports in a browser")
    web.add_argument("--port", type=int, default=8321)

    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--sample", action="store_true", help="invented data, kept in its own database")
    shared.add_argument("--notify", choices=notify.CHANNELS, help="send the result (default: off)")

    r = commands.add_parser("rates", parents=[shared], help="mortgage rates ETL")
    r.add_argument("--config", default="configs/rates/rates.yml")

    h = commands.add_parser("homes", parents=[shared], help="real estate deal desk")
    h.add_argument("--input", help="folder of saved listing files, instead of RentCast")
    h.add_argument("--config", default="configs/homes/buy_box.yml")

    c = commands.add_parser("cars", parents=[shared], help="car lease agent")
    c.add_argument("--config", default="configs/cars/gle_350.yml")
    c.add_argument("--feed", help="RSS file or https address (default: SCOUT_CARS_FEED in .env)")
    c.add_argument("--now", help="UTC time to run as, for replays (default: now)")
    c.add_argument("--make")
    c.add_argument("--model")
    c.add_argument("--max-monthly", type=float)
    c.add_argument("--max-effective-pct", type=float)
    c.add_argument("--min-miles-per-year", type=int)
    c.add_argument("--regions", nargs="+")
    c.add_argument("--use-claude", action="store_true", help="read posts the patterns miss")
    return top


def use_sample_database(output, fresh=False):
    """Invented data gets its own database, so it can never mix with real data."""
    path = Path(output).resolve() / "demo.duckdb"
    path.parent.mkdir(parents=True, exist_ok=True)
    if fresh:
        path.unlink(missing_ok=True)
    os.environ["SCOUT_DB"] = str(path)


def run_rates(args):
    return rates.run(args.output, args.config, sample=args.sample)


def run_homes(args):
    return homes.run(args.output, args.config, input_dir=args.input, sample=args.sample)


def run_cars(args):
    feed = SAMPLE_FEED if args.sample else args.feed or os.environ.get("SCOUT_CARS_FEED")
    if not feed:
        raise SetupError("No forum feed given. Use --feed with a file or an https address, or set SCOUT_CARS_FEED "
                         "in .env. Read the site's terms first. To try it on invented posts, add --sample.")
    now = args.now or (SAMPLE_NOW if args.sample else None)
    return cars.run(args.config, feed, args.output, sample=args.sample,
                    now=datetime.fromisoformat(now).replace(tzinfo=UTC) if now else None,
                    use_claude=args.use_claude, make=args.make, model=args.model,
                    max_monthly=args.max_monthly, max_effective_pct=args.max_effective_pct,
                    min_miles_per_year=args.min_miles_per_year, regions=args.regions)


COMMANDS = {"rates": run_rates, "homes": run_homes, "cars": run_cars}


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    load_env()
    args = parser().parse_args(argv)
    if args.command == "web":
        from scout.web.app import serve  # only this command needs Flask
        serve(args.port, args.output)
    elif args.command == "demo":
        use_sample_database(args.output, fresh=True)
        for name, run in COMMANDS.items():
            notify.send(None, run(parser().parse_args(["--output", args.output, name, "--sample"])))
    else:
        if args.sample:
            use_sample_database(args.output)
        ctx = COMMANDS[args.command](args)
        logging.getLogger("scout").info("%s | notify    %s", args.command, notify.send(args.notify, ctx))


if __name__ == "__main__":
    try:
        main()
    except (SetupError, SourceRefused) as problem:
        sys.exit(f"\n{problem}")
    except requests.RequestException as problem:
        sys.exit(f"\nCould not reach the source ({type(problem).__name__}). Check the connection and try again.")
