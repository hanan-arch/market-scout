# Real estate deal desk

Screens small multifamily buildings (2 to 8 units) every week and answers one question: what is the most we can pay?
Every building goes through the same 18 checks, and the best ten get a full analysis.

![Deal brief](homes_brief.png)

## Set up

1. Create a free account at [rentcast.io/api](https://www.rentcast.io/api) and make an API key.
2. Copy `.env.example` to `.env` and set `RENTCAST_API_KEY`.
3. Set the towns, price range and returns in `configs/homes/buy_box.yml`, or on the settings page.
4. Run `python -m scout homes`. The brief lands in `output/homes_brief.html`.

To look first without a key, add `--sample`.

## What we look for

2 to 8 units, $500,000 to $2,000,000. In towns more than 40 minutes from Midtown, only 4 units or more, from $800,000.
Both are in `configs/homes/buy_box.yml`.

## Each building, in detail

Every building has an income and expense table, per month and per year, at the asking price and at the most we would pay:
rent, each cost line, mortgage, cash flow, the cash needed to buy, cash-on-cash return and cap rate. If you know the rent,
type it under "Your call" in the building and the next run works from your number.

![One building, in full](deal_analysis.png)

## What it costs

RentCast's free plan is 50 requests a month. It bills for extra ones and has no cap of its own, so the cap is in the code.

| Request | How many | Kept |
|---|---|---|
| Search one town | 4 a run, one per town | for the day, so a second run that day is free |
| Property record: unit count, tax bill | up to 5 a run | for good |

Run weekly, that is at most 9 x 5 = 45 requests in any 31 days. Running it daily would use up the plan in a week.

- **Hard limit: 45 requests in any 31 days.** Each one is written to `.cache/rentcast/requests.log` before it is sent, so
  a crash cannot undercount. At the limit, nothing more is sent, and the brief says so.
- **No retries.** If RentCast refuses the key, the plan or the pace, the run stops asking.
- The count only covers this folder. Requests made elsewhere with the same key are not seen, and deleting
  `.cache/rentcast` resets the count.

Lookups go to buildings inside the price range, cheapest per bedroom first. The rest wait for the next run, and the brief
says how many are waiting.

## Flow

1. **Rates.** Uses the stored FRED rate, and loads it again when the latest week is more than 9 days old. Real listings
   never use sample rates.
2. **Collect.** `scout/homes/sources/` has one file per site. Each returns the same `Listing`. If a site or a town fails,
   the others still run and the brief names the gap.
3. **Load.** One row per listing, per site, per day. Keeping every day is what makes price cuts visible.
4. **Model.**

| dbt model | One row per | What it does |
|---|---|---|
| `stg_homes__listings` | listing, site, day | light cleaning |
| `int_homes__daily_prices` | building, day | merges sites, keeps the lowest price, finds price moves |
| `int_homes__current_listings` | building | still on the market in the latest run |
| `int_homes__income` | building | rent in, costs out |
| `int_homes__offers` | building | the most we can pay |
| `int_homes__returns` | building | cash flow at the asking price and at our max, and when things go wrong |
| `int_homes__five_years` | building, price | buy, hold five years, sell, compared with an index fund |
| `homes_checks` | building, check | the checklist: pass, warn, fail or unknown, and why |
| `homes_cases` | building, price, case | a bad year, a normal one, a good one |
| `homes_deals` | building | verdict, offer, rank, and how much of it rests on facts |
| `homes_price_changes` | price move | sellers who moved |
| `homes_rate_sensitivity` | building | the same deal at this week's mortgage rate |

5. **Public records.** Real runs only, New Jersey and New York City. The best 40 buildings are looked up, priced again
   with what came back, and not asked again for 30 days. See below.
6. **Report.** The top 10, each with what speaks for it and against it, all 18 checks, three cases, the options, five years
   against an index fund, questions for the broker and a first message to copy. Also, sellers who changed the price.
7. **Message.** The same deals, shorter, as an email or a Slack post. See [schedule.md](schedule.md).

## The 18 checks

"Unknown" means nobody looked yet. It is never counted as a pass.
For New Jersey and New York City, public records answer some of the right column when they find the building.

| Answered by the program | Answered by you |
|---|---|
| Buy box, First screen, Bedrooms, Rent today, **Cash flow at our max**, Stress test, **Fresh listing**, **Close to Manhattan**, **Rent control**, Rent after renovation, Seller, Beats an index fund | **Legal units**, **Condition**, **Sold prices nearby**, **Open violations**, Flood zone, **Street View** |

When a check in bold fails, the building rates "Low offer" at best, whatever the numbers say.

The free listing data does not answer the six on the right. Look them up, and write what you found in
`inbox/homes/checked.csv` (or `checked.csv` in the `--input` folder). The next run uses it:

```
address,city,check,status,note
12 Example Ave,Newark,Legal units,pass,The certificate says 3 units
12 Example Ave,Newark,Street View,warn,Two empty shops on the block
```

Status is `pass`, `warn` or `fail`. A misspelled check stops the run, so an answer cannot get lost.

A program can write answers too, in `findings.csv` next to it. What you wrote in `checked.csv` wins.

## All buildings

The web app (`python -m scout web`) has an "All buildings" tab with every priced building, not only the top 10. Filter by
town, verdict, units, asking price, posted rent, rent control or street, sort by any column, download the rows as CSV,
and record a decision on a row. It shows what the last run wrote to `output/homes_all.json`.

## Decisions

When you decide about a building (pass, watch, tour or offer), it leaves the top 10 and shows under "Already decided".
Use the settings page, or `inbox/homes/decisions.csv`:

```
address,city,decision,note,decided_on
12 Example Ave,Newark,tour,Ask about the boiler,2027-01-04
```

## Public records

| Where | Source | Gives |
|---|---|---|
| New Jersey | state tax list (MOD-IV, `maps.nj.gov`) | legal units, last year's tax bill, last sale |
| New York City | NYC Open Data: PLUTO, ACRIS, HPD | legal units, open violations, last sale |

Open government data, no key, one request a second. Only facts about the building: owner names are never asked for.
A record counts only when its house number matches, so the lot next door is not mistaken for this one. A lookup that
fails is named in the brief and tried again next time. Other states have no source yet, so the check stays "not checked".

The offer formula is worked through in [offer_math.md](offer_math.md).

## Your own list

Any tool you run yourself can feed this project one file per day:

```
inbox/homes/2027-01-04/listings.csv
```

Only `address`, `city`, `units` and `price` are required. Optional columns make the answer better: `beds`, `annual_tax`,
`posted_rent`, `listed_on`, `link`, `year_built`, `market_rent` (a local number beats the town average),
`sold_price_nearby` (we never offer more than 10% above it), `renovation_per_unit`, `latitude` and `longitude` (needed
for public records). A blank means "not known".

## Using listings you saved yourself

Save each site's results into a folder per day, then run `python -m scout homes --input inbox/homes`. No key needed.

```
inbox/homes/2027-01-04/redfin.csv     saved-search download, plus UNITS, ANNUAL TAX, MONTHLY RENT
inbox/homes/2027-01-04/loopnet.html   saved results page
inbox/homes/2027-01-04/crexi.json     saved results
```

Rows from other sources can also arrive in the inbox `listings.csv` (see "Your own list"), written by a private collector
that you run yourself. That path is the normal list reader. The part that is untested is reading their site exports:
the LoopNet and Crexi readers match the invented samples in this repo and have **not been tested on a real export**.
Expect to adjust field names; each site is one file.

## Known limits

- The RentCast source is built from its documentation and tested against a stand-in, not yet against the live API.
- RentCast listings have no rent, so today's rent is assumed to be 18% under market. The brief marks those deals.
- The unit count and tax bill are kept from the first lookup. To read one again, delete its file in
  `.cache/rentcast/properties/`.
- A town with 500 or more matching listings may be cut off. The brief says so when it happens.
- A tax bill under 35% of the town's usual one is treated as partial, and the usual one is used instead.
- The five-year result grows rents and costs by 3% a year, also in towns that may allow less.
- Bedrooms are split evenly across units. When a listing has no bedroom count, two per unit are assumed.
- Commercial loans are sized by loan-to-value only. A lender would also check debt coverage.
- An old building under rent stabilization with no posted rent gets no price at all. Its legal rents can be far under
  the market, so any number would be a guess.
- Rent rules are read from town codes and simplified to one cutoff, an age limit and whether a new tenant can pay market
  rent. Confirm with the town before an offer. This is not legal advice.
- New towns need a row in `dbt/seeds/homes_markets.csv`: state, rents, usual tax rate, the rent rule, and which records
  office covers it. Listings in a town without a row are left out, and the brief names the town.
