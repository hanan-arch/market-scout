# Car lease agent

You say which car and what budget. It reads a forum feed and speaks up when something fits, or when it missed posts.

For a new search only a config file changes: "Add a car" on the settings page writes one. Nothing in the code is tied
to one model.

A plain `python -m scout cars` searches for the Mercedes GLE 350. Other cars you add sit next to it in `configs/cars/`,
and `configs/cars/examples/` holds two more to copy. The GLE 450 search is a second config:
`--config configs/cars/examples/gle_450.yml`.

```yaml
name: BMW X5
make: BMW
model: X5 xDrive40i
max_monthly: 900
max_effective_pct: 1.05
min_miles_per_year: 10000
regions: [NJ, NY, CT, PA]
allow_demo: false
```

## Run it

```
python -m scout cars --sample                                 # invented posts, no setup
python -m scout cars --feed posts.rss                         # a feed you saved, or an https address
python -m scout cars --config configs/cars/examples/bmw_x5.yml         # feed address from SCOUT_CARS_FEED in .env
```

## Which feed?

No forum address ships with this project. You choose one, and you need permission to read it automatically. For example,
Leasehackr's robots.txt allows `/posts.rss`, but its terms ban automated crawling and scraping. Passing robots.txt is not
permission, so ask the site first. If a site refuses a request, the agent stops and says so. It does not work around it.

## Each run

1. **Read** the RSS feed. Quoted replies are dropped, because those numbers belong to someone else.
2. **Check coverage.** Each run looks back 75 minutes, or to where the last finished run stopped reading if that is
   longer ago. So after a night with the computer off, the first run catches up. A feed holds only the latest posts: if it
   does not reach back that far, or looks cached, the report says which hours were missed.
3. **Extract** the offers: MSRP, monthly, months, due at signing, broker fee, miles, state, demo or new, and whether tax is
   included (yes, no, or not stated). Color and the discounts it names are kept for the reader.
4. **Score and check.** `(monthly x months + due at signing + broker fee) / months`, then as a % of MSRP. That puts leases on cars of
   different prices on one scale. Then eight checks: new or demo, state, miles, budget, price for the car, tax, broker fee,
   incentives. A fail skips the offer. What the post does not say becomes a question to ask before you call.
5. **Remember.** An offer is shown as new once, even when runs overlap. It counts as shown only after the message went
   out, so if a run fails halfway, the next one shows the deal again. At worst you hear about a deal twice, never zero
   times.
6. **Report** every new deal with its checks and the gap to your benchmark in dollars a month, and why the others were
   skipped.

![Car alert](cars_alert.png)

Posts that name the car and contain numbers, but give no offer, are not dropped quietly:

| Post | Where it goes |
|---|---|
| Numbers missing or unclear | "Could not read the numbers", with a link |
| Someone handing over their lease | "Lease transfers", not compared with new leases |
| Marked sold, expired or no longer available | Counted. In a list of cars, only the sold one is left out |

## How it reads a post

One post can list several cars, so the text is first cut into one piece per car. A piece becomes an offer only when the
MSRP, monthly, months and due at signing are each stated exactly once. **Any doubt means no offer.** Price ranges, masked
prices, two quotes for one car, one-pay leases, trade-in money and "looking for $600 a month" all go to a human.

With `--use-claude` and an `ANTHROPIC_API_KEY`, posts the patterns cannot read are sent to Claude, which returns fields
only. Numbers outside a believable range are rejected, and the score is always calculated in Python. Tests cover this step
with a stand-in, not the live API.

## More than one version, and what else it reads

- **Other versions count.** `variants: [GLE 450e]`. Each offer says which version it is, and a second version is also
  compared in dollars with your `benchmark` deal.
- **Cheap versions you are not hunting** (`cheap_variants`, say a coupe) get one line, only at the standout level.
- **Worth a look.** `wanted_colors` or `wanted_words` show a car whose price alone is too high. Verdict: `look`.
- **More from each post:** miles already on a demo, "% off", "CA residents only" and "pickup only".
- **Estimated MSRP** (from a private feed) is flagged, is never a standout, and stays out of the market numbers.
- **`tax_rate`** estimates the cost of a price posted before tax. It does not change the score.
- **An edited price is a new deal.** The same post at a new price is shown again.
- `--notify mac` shows a macOS notification.

## Private feed file

For a source you may read by hand but a public program may not. Keep the reading part private and have it write
`inbox/cars/lease_feed.json` (`inbox/` is git-ignored), then:

```
python -m scout cars --feed inbox/cars/lease_feed.json --notify mac
```

```json
{
  "version": 1,
  "written_at": "2026-12-30T15:00:00Z",
  "checked_from": "2026-12-30T13:45:00Z",
  "checked_to": "2026-12-30T15:00:00Z",
  "gaps": ["one thread page did not load"],
  "notes": ["anything your collector wants you to read"],
  "posts": [{"id": "a1", "title": "...", "body": "text or HTML", "link": "https://...", "posted_at": "2026-12-30T14:00:00Z"}],
  "offers": [{"id": "q1", "title": "Dealer quote", "posted_at": "2026-12-30T14:00:00Z", "model": "GLE 450",
              "msrp": 84000, "monthly": 600, "term_months": 24, "due_at_signing": 3000, "miles_per_year": 10000}]
}
```

- Only `written_at` is required. `posts` are read like any feed. `offers` are already read, for example a quote a dealer
  sent you. An offer needs `id`, `posted_at`, `model`, `msrp`, `monthly`, `term_months` and `due_at_signing`.
- Optional on an offer: `link`, `broker_fee`, `miles_per_year`, `region`, `is_demo`, `odometer_miles`, `tax_included`,
  `color`, `incentives`, `discount_pct`, `msrp_estimated`, `notes`.
- An offer older than 7 days, or for another car, is ignored. One with an impossible number goes to "could not read".
- The report names a gap when: the file lists one, it is more than 3 hours old, it does not say which hours it checked,
  or the checked hours start after the last finished run stopped.
- To keep your real benchmark and budget out of the repo, copy `configs/cars/gle_350.yml` into `inbox/cars/` and pass it
  with `--config`.

## Facts about the car

From free official sources with no account and no key. Kept for a week in `.cache/cars/`. A sample run shows invented
values and makes no call. A source that fails is listed as "Not checked". `SCOUT_CARS_FACTS=off` turns this off.

| What | Source | Terms |
|---|---|---|
| Recalls for the model years in `model_years` | [NHTSA recalls API](https://www.nhtsa.gov/nhtsa-datasets-and-apis) | US government data, published for public use |
| MPG, yearly fuel cost, electric range | [fueleconomy.gov web services](https://www.fueleconomy.gov/feg/ws/) (EPA and DOE) | US government data |
| Average 60-month new car loan rate | [Federal Reserve G.19](https://www.federalreserve.gov/releases/g19/current/) | [Public domain, cite the Board](https://www.federalreserve.gov/disclaimer.htm) |

- The loan line is not a like-for-like comparison: after the loan you own the car.
- NHTSA names models loosely and its list of names is incomplete, so no result does not mean no recall. Check the VIN.
- These are documented API calls, so they do not go through the robots.txt check used for web pages
  (`api.nhtsa.gov` answers 403 to `robots.txt` because it has none). A refused call is reported, not retried.
- FRED was not used for the loan rate: its terms restrict keeping copies.
- **Not yet run against the real service:** fueleconomy.gov was down for maintenance on December 31, 2026. Its code is
  tested with made-up answers only.

## Known limits

- **It can only catch up as far as the feed reaches.** After a long break the older posts are gone from the feed. The
  report names the hours it could not read, and does not fetch them another way.
- A post that shows up late, with an earlier time than posts already read, is seen only within the 75 minutes.
- **It can still be wrong about whose numbers they are.** Other cars are recognised from a list of makes and models. If a
  post gives half the numbers for your car and the other half for a model that is not on the list, they can be joined.
  In a thread about your car, a reply about "my wagon" looks like your car. Open the post before you call.
- Only the written name is matched. `X5 xDrive40i` does not find a post that says just "X5".
- A list with one shared line, such as "all 24/10k, $3,000 DAS", is usually not read.
- Tax is recorded but not added, so a price before tax looks better than one with tax.
- A fee that is not called a broker fee is not added. Refundable deposits inside the amount due count as cost.
- With several states in a post, the first one is used.
- The formats in the tests are common ways to write a lease, with invented numbers. It has not been measured on a live forum.

## On a schedule

Run it hourly. The window is 75 minutes, so runs overlap by 15, and a missed run is caught up by the next one. With cron:

```
21 * * * * cd /path/to/market-scout && .venv/bin/python -m scout cars
```
