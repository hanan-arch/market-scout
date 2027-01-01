# market-scout

Three small data products for three real decisions: which small building to buy, which car to lease, and what this
week's mortgage rate does to both. Each one collects data, checks it, applies rules you can read, and ends in one report
that can be sent to Slack or email.

Python collects. [dbt](https://www.getdbt.com/) on [DuckDB](https://duckdb.org/) models and tests. Flask serves a small
settings page. It all runs on your own computer, with no server and no cloud account.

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
| [Real estate deal desk](docs/homes.md) | What is the most I should pay for this building? | RentCast API, free key, or your own files | Offer price solved backwards from the return I need, 18 checks per building, a five-year comparison with an index fund, a hard limit on API requests |
| [Car lease agent](docs/cars.md) | Did a lease worth calling about just get posted? | A forum RSS feed you have permission to read, or your own file | Refuses a post when it cannot tell which car a number belongs to, shows each deal once, names the hours it could not read |
| [Mortgage rates ETL](docs/rates.md) | Did the rate move because of Treasuries or lenders, and what does it cost? | FRED, no key | Safe to re-run, takes late revisions, splits a move into Treasury and spread, feeds the deal desk |

I started these as AI-assisted routines I ran for myself. This repo is the cleaned-up, tested version.

![Daily deal brief](docs/homes_brief.png)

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

Pick the car, budget and states, the towns and returns for buildings, or the loan sizes in the rates report. Then run it
and open the report from the same page. It edits the YAML files in `configs/`, so the command line and the page always
agree. It only answers requests from your own computer.

To run on a schedule, or get results by Slack or email, see [docs/schedule.md](docs/schedule.md).

## All buildings

Every building the last run priced, with filters for town, verdict, units, price, posted rent and rent control, sorting,
a summary by town, CSV download and a pass, watch, tour or offer choice on each row.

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
