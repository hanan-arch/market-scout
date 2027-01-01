# market-scout

**Stop checking listing pages and rate news by hand.** You say what you are looking for once, and market-scout tells you
what is worth your time, and why.

| You want to | You give it | You get back |
|---|---|---|
| Find your next investment building | towns, price range, units and the return you need | a ranked list, the most you should pay for each, 18 checks and questions for the broker |
| Lease your next car | the car, your monthly limit and states | each deal that fits, its true monthly cost and what to ask before you call |
| Know where your mortgage stands | the day, amount and rate of your loan | what you pay, what you still owe and what refinancing would change |

![Top deals](docs/homes_brief.png)

Open any building for the full analysis: income and every expense, cash needed, returns, the 18 checks and three cases.

![One building, in full](docs/deal_analysis.png)

**Car leases**

![Car leases](docs/cars_alert.png)

**Mortgage**

![Mortgage rates](docs/rates.png)

## Where the data comes from

**This project does not scrape websites.** It reads data you are allowed to have, checks it and does the math.

| Project | Out of the box | For your own real data |
|---|---|---|
| Mortgage rates | live from FRED, the Federal Reserve's public data, no key | nothing to set up |
| Real estate | invented sample buildings | a `listings.csv` file you save, or the RentCast API with a free key |
| Car leases | invented sample posts | a `lease_feed.json` file, or a forum RSS feed you have permission to read |

The two files are written by a **collector you run yourself**, which is not part of this repo. It can be you with a
spreadsheet, or an AI agent on a daily schedule that opens pages in a browser and writes the file. [prompts/](prompts/README.md)
has ready prompts for that. Many sites ban automated reading, so check their terms first.

```
your collector  ->  inbox/*.csv or *.json  ->  Python loads  ->  DuckDB  ->  dbt models and tests  ->  pages and reports
FRED API        --------------------------->  Python loads
```

## How it tells you

Open the app on your computer to see the results. It can also **send them to you** by email or Slack: add
`--notify email` or `--notify slack` to a scheduled run. This is off until you add your mail account or webhook to `.env`.
See [schedule and messages](docs/schedule.md).

## How it is built

Python collects. [dbt](https://www.getdbt.com/) on [DuckDB](https://duckdb.org/) models and tests. A small Flask app on your
own computer shows the results and edits the settings. No server and no cloud account.

```mermaid
flowchart LR
  subgraph in["Sources"]
    api["RentCast API<br/>FRED CSV<br/>forum RSS<br/>public records"]
    files["files you save, or your<br/>own collector writes"]
  end
  py["Python<br/>collect and check"]
  raw[("DuckDB<br/>raw tables")]
  dbt["dbt<br/>staging, intermediate, marts<br/>with tests"]
  out["HTML report"]
  msg["Slack, email or<br/>Mac notification<br/>(off by default)"]
  cfg["YAML settings<br/>and web page"]

  api --> py
  files --> py
  cfg --> py
  py --> raw --> dbt --> out --> msg
```

More detail: [how it is built](docs/architecture.md), [the dbt project](docs/dbt.md) and [how to work on it](docs/development.md).

## The three projects

| Project | Question it answers | Real source | What is interesting inside |
|---|---|---|---|
| [Real estate deal desk](docs/homes.md) | What is the most I should pay for this building? | `listings.csv` or RentCast API | Offer price solved backwards from the return I need, 18 checks per building, a five-year comparison with an index fund, a hard limit on API requests |
| [Car lease agent](docs/cars.md) | Did a lease worth calling about just get posted? | `lease_feed.json` or an RSS feed | Refuses a post when it cannot tell which car a number belongs to, shows each deal once, names the hours it could not read |
| [Mortgage rates ETL](docs/rates.md) | Did the rate move because of Treasuries or lenders, and what does it cost? | FRED, no key | Safe to re-run, takes late revisions, splits a move into Treasury and spread, feeds the deal desk |

I started these as AI-assisted routines I ran for myself. This repo is the cleaned-up, tested version.

## Quick start

**On a Mac, without a terminal:** download the project, unzip it and double-click `Start Market scout.command`. The first
start installs what it needs, which takes a few minutes, then the app opens in your browser. It needs Python 3.11 to 3.14
from [python.org](https://www.python.org/downloads/). The first time, macOS may block a downloaded script: allow it in
System Settings, Privacy & Security, "Open Anyway".

**From a terminal:**

Needs Python 3.11 to 3.14, on macOS or Linux.

```bash
make setup && source .venv/bin/activate
make demo                      # all three, offline, on invented data
python -m scout rates          # real mortgage rates, no key needed
```

Reports land in `output/`.

To use your own accounts, copy `.env.example` to `.env` and fill in only what you need:

| Command | Needs |
|---|---|
| `python -m scout rates` | nothing |
| `python -m scout homes` | `RENTCAST_API_KEY`, free for 50 requests a month |
| `python -m scout homes --input inbox/homes` | nothing, reads listings you saved or [your own list](docs/homes.md#your-own-list) |
| `python -m scout cars` | `SCOUT_CARS_FEED`, or `--feed` with a file, an address or [a private file](docs/cars.md#private-feed-file) |
| `... cars --use-claude` | `ANTHROPIC_API_KEY`, optional, for posts the patterns cannot read |

If something is missing, the command says what and why. Add `--sample` to run any one of them on invented data.

## Change what it looks for

```bash
make web                       # then open http://127.0.0.1:8321
```

![Settings page](docs/settings.png)

Pick the car, budget and states, or the towns and returns for buildings. Your loan is typed on the Mortgage page. It edits the YAML files in `configs/`, so the command line and the page always
agree. It only answers requests from your own computer.

To run on a schedule, or get results by Slack or email, see [docs/schedule.md](docs/schedule.md).

## All buildings

Every building the last run priced, with filters for town, verdict, units, price, posted rent and rent control, sorting,
CSV download and a pass, watch, tour or offer choice on each row. Each town in the list shows how many are worth a look.

![All buildings](docs/buildings.png)

## Bring your own data

[prompts/](prompts/README.md) has ready-made prompts that turn listings you opened, lease posts you saved and what you
find about a building into the files the app reads. They stay in `inbox/`, which git ignores.

## Where things are

```
scout/            collection, scoring and reports, one folder per project
  core/           shared: polite HTTP client, DuckDB loads, settings, step runner, messages
  web/            the settings page
dbt/models/       staging, intermediate and marts, one folder per project
dbt/seeds/        assumptions as data: town rents, rent rules, expense rates
configs/          what to look for
sample_data/      invented data, rebuilt by scripts/make_sample_data.py
tests/            Python tests. SQL tests live in dbt/
docs/             one page per project, plus architecture, development and scheduling
```

## Decisions worth explaining

- **Each rule lives in one place you can read.** The offer math is SQL, with its assumptions in seeds and settings, so
  changing one is a one-line diff. Lease scoring is a short Python file, because a deal is judged the moment it is read.
  A dbt test recalculates the lease cost in SQL, and the two have to agree.
- **Real and invented data never meet.** Sample runs have their own database.
- **"Not checked" is an answer.** Some things no free source knows, such as the legal unit count or the state of the
  kitchen. They show as not checked until a person fills them in, and never count as a pass.
- **A gap is reported, never hidden.** If a source fails or a feed is stale, the report says so. "Nothing new" has to
  mean exactly that.
- **When in doubt, no number.** A post that looks incomplete or ambiguous goes to a list for a person to check.
- **The model reads, the code calculates.** The optional Claude step turns messy text into fields. It never does the math.
- **A refusal is an answer.** The HTTP client obeys robots.txt and stops on a block. Listing sites are read from files
  you save, not scraped.
- **Every load can be re-run.** Same day in, same rows out.

## What is real and what is not

The rules and thresholds are working defaults that you change on the settings page. The buildings, forum posts and rates in `sample_data/`, and the screenshots,
are invented, because real listings belong to the sites that publish them. Town rents and rent-control cutoffs are rounded
working assumptions. Nothing here is investment advice.

Built with Claude as a coding assistant.

## License

[MIT](LICENSE). The data you collect with it keeps its source's terms.
