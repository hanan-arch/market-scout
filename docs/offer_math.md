# How the offer is calculated

Most calculators take a price and return a yield. This one takes the yield we need and returns the price.

**Example: 3 units, asking $800,000, net operating income (NOI) $52,000 a year.**
Loan: 75% of price, 7%, 30 years. Closing: 3%. Work: $15,000 a unit to renovate plus $5,000 a unit in reserve, so $60,000.

**1. Cap rate test.** The building must earn 7% of its price.

    52,000 / 0.07 = 742,857

**2. Cash-on-cash test.** After the mortgage, we must earn 6% on the cash we put in.

Each $1 borrowed costs $0.07984 a year, so each $1 of price costs 0.75 x 0.07984 = 0.05988 in loan payments.
Each $1 of price also needs 0.25 + 0.03 = 0.28 in cash, on top of the $60,000.

    (52,000 - 0.06 x 60,000) / (0.05988 + 0.06 x 0.28) = 631,218

The lower one wins: **$631,218 at today's rents.**

**3. Rent upside.** At market rents the building supports more than the asking price, so that limit is the $800,000 ask.
We pay for at most half of the upside. The other half is our reward for doing the work.

    (631,218 + 800,000) / 2 = 715,609, rounded down to $715,000

**4. Rent control.** If it applies, raising rents is not ours to count on. Step 3 is skipped and the max is $630,000.
Where a new tenant can be charged market rent, step 3 counts again. An old stabilized building with no posted rent gets
no price at all.

**4b. Sold prices.** When we know what similar buildings sold for, the max is never more than 10% above that.

**5. Verdict.** 715,000 / 800,000 = 89% of asking. At 85% or more we pursue. At 70% or more we make a low offer.
If the rent is a guess, or a key check failed, the most it can be is a low offer.
Below that we pass. Some failed checks, such as rent control or an old listing, hold a building at "Low offer" whatever the numbers say.

**6. Against an index fund.** Each building is also run for five years: income in, mortgage and costs out, then sold with a
6% selling cost. The result is a yearly return on the cash put in, next to the 8% the same cash might earn in an index
fund. It is shown twice, with prices rising 2% a year and with prices flat, because a deal that only works when prices
rise is a bet on prices. The model is `int_homes__five_years`.

The cash-on-cash test always sets the renovation budget aside, so it is on the cautious side. The "cash to buy" shown
for a building is what that plan really spends: down payment, closing, the reserve, and renovation only when the max
counts on raising rents.

This example is a unit test in `dbt/models/homes/marts/_homes.yml`.

The 7%, the 6% and the $15,000 are settings in `configs/homes/buy_box.yml`. The other numbers are in
`dbt/dbt_project.yml` and `dbt/seeds/homes_expense_rates.csv`. Changing a setting does not change this test.
