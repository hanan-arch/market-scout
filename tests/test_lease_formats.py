"""The ways people really write a lease on the forum. Numbers are invented; the formats are real."""
import pytest

from scout.cars.criteria import Criteria
from scout.cars.extract import is_sold, is_transfer, read_offers

GLE = Criteria(name="GLE", make="Mercedes", model="GLE 450", exclude=["GLE 450e"])


def one(body, title="GLE 450"):
    offers = read_offers(title, body, GLE)
    assert len(offers) == 1, offers
    return offers[0]


@pytest.mark.parametrize("body, msrp, monthly, due", [
    ("$57,120 MSRP $25,000 DAS 24/10k $300/mo", 57120, 300, 25000),        # number before the label
    ("$163K MSRP, $2359 DAS, 36/10k, $1,900/month", 163000, 1900, 2359),   # thousands as K
    ("MSRP 80K 24/10k $599/mo $2K DAS", 80000, 599, 2000),
    ("MSRP: $84,500 24/10k $655/mo $0 DAS", 84500, 655, 0),
    ("MSRP: $84,500 24/10k $655/mo $0 Down", 84500, 655, 0),
    ("MSRP $84,500 24/10k $655 per month Drive-Off: $3,500", 84500, 655, 3500),
    ("MSRP $84,500 24/10k $359.62/mo + tax, $1,000 due at signing", 84500, 359.62, 1000),
    ("Monthly $599 DAS $1,900 MSRP $84,500 24/10k", 84500, 599, 1900),     # label before the number
    ("$84,500 MSRP 24/10k $599 monthly $1,900 DAS", 84500, 599, 1900),
    ("7% off MSRP $84,500, 24/10k, $599/mo, $1,900 DAS", 84500, 599, 1900),
])
def test_money_formats(body, msrp, monthly, due):
    terms = one(body)
    assert (terms.msrp, terms.monthly, terms.due_at_signing) == (msrp, monthly, due)


@pytest.mark.parametrize("text, term, miles", [
    ("24/7.5K", 24, 7500), ("36months/10K miles", 36, 10000), ("24 mo / 12k", 24, 12000),
    ("36 months, 714 miles per month", 36, 8568), ("24 months 10,000 miles/year", 24, 10000)])
def test_term_formats(text, term, miles):
    terms = one(f"MSRP $84,500 $655/mo $2,000 DAS {text}")
    assert (terms.term_months, terms.miles_per_year) == (term, miles)


@pytest.mark.parametrize("text, included", [
    ("$655/mo + tax", False), ("$655/mo plus tax", False), ("$655/mo including tax", True),
    ("$655/mo tax included", True), ("$655/mo", None)])
def test_tax_is_recorded(text, included):
    assert one(f"MSRP $84,500 24/10k $2,000 DAS {text}").tax_included is included


def test_each_car_keeps_its_own_numbers():
    body = ("BMW X5\nMSRP $76,000 36/10k $689/mo $2,900 DAS\n"
            "GLE 450\nMSRP $84,500 24/10k $655/mo $3,000 DAS\n"
            "GLE 450 loaner\nMSRP $88,000 24/10k $479/mo $2,400 DAS")
    offers = read_offers("Year end deals", body, GLE)
    assert [(o.msrp, o.monthly, o.is_demo) for o in offers] == [(84500, 655, False), (88000, 479, True)]


@pytest.mark.parametrize("body", [
    "GLE 450 MSRP $84,500 24/10k $655/mo\nBMW X5 MSRP $76,000 36/10k $689/mo $2,900 DAS",   # DAS is the X5's
    "MSRP $76,000 36/10k $689/mo $2,900 DAS BMW X5\nMSRP $84,500 24/10k $655/mo $3,000 DAS GLE 450",  # car comes last
    "GLE 450 MSRP $84,500 24/10k $655/mo $3,000 DAS or 36/10k $700/mo $3,000 DAS",           # two quotes, one car
    "GLE 450 sold out. X5 MSRP $76,000 36/10k $689/mo $2,900 DAS",
    "GLE 450 MSRP: $84,XXX 24/10k $655/mo $3,000 DAS",                                       # masked price
    "GLE 450 15% off MSRP, 24/10k $655/mo $3,000 DAS",
    "GLE 450e MSRP $86,000 24/10k $520/mo $2,500 DAS",
    "GLE 450 for $600/mo, PM me"])
def test_doubt_means_no_offer(body):
    assert read_offers("Deals", body, GLE) == []


def test_numbers_about_another_car_in_a_thread_about_ours_are_not_used():
    assert read_offers("GLE 450 deals", "My X5: MSRP $76,000 36/10k $689/mo $2,900 DAS", GLE) == []


def test_sold_and_transfers_are_recognised():
    assert is_sold("SOLD - GLE 450") and is_sold("This one is no longer available")
    assert is_sold("Update: deal expired")
    assert not is_sold("The dealer sold me on the GLE 450")
    assert is_transfer("GLE 450 15 Mo Left") and is_transfer("Lease transfer, GLE 450")
    assert not is_transfer("They transfer your plates for free")


def test_ordinary_words_and_prices_are_not_taken_for_cars():
    assert one("Signed a 24 month lease: MSRP $84,911 $655/mo $2,000 DAS 24/10k").msrp == 84911


@pytest.mark.parametrize("body, msrp, monthly, due", [
    ("Selling price $75,000\nMSRP $84,500\n24/10k\n$655/mo\n$3,000 DAS", 84500, 655, 3000),     # one number per line
    ("MSRP $84,500 24/10k $655/mo Acquisition fee $1,095 DAS $3,000", 84500, 655, 3000),        # a fee before a label
    ("MSRP $84,500 24/10k $655/mo $0 down, $3,000 DAS", 84500, 655, 3000),                      # $0 down is not $0 DAS
    ("MSRP $84,500 24/10k $655/mo $3,000 DAS, effective $780/mo", 84500, 655, 3000),
    ("MSRP $84,500 | 24/10k | $655+tax/mo | $3,000 DAS", 84500, 655, 3000),
    ("MSRP – ~$84,500\nMonthly – $655\nDAS – $3,000\n24/10k", 84500, 655, 3000),
    ("MSRP 84,500, 24/10k, 655/mo, $3,000 DAS", 84500, 655, 3000),                              # no dollar sign
    ("MSRP: $84,500\nSelling Price: $76,050\nMonthly Payment: $655.12\nDrive-Off Amount: $3,000\nMonths: 24\n"
     "Annual Mileage: 10000\nMF: .00192\nResidual: 62%", 84500, 655.12, 3000),                  # calculator output
])
def test_numbers_go_to_the_right_label(body, msrp, monthly, due):
    terms = one(body)
    assert (terms.msrp, terms.monthly, terms.due_at_signing) == (msrp, monthly, due)
    assert (terms.term_months, terms.miles_per_year) == (24, 10000)


@pytest.mark.parametrize("body", [
    "MSRP $84,500 24/10k one pay, $15,600 DAS, works out to $650/mo",        # the monthly is already inside the DAS
    "MSRP $84,500 24/10k $780/mo effective with $3,000 DAS",                 # same: would count the DAS twice
    "MSRP $84,500 24/10k $455/mo $0 DAS after $6,000 trade equity",          # part of the price is hidden
    "MSRP $84,500 24/10k. Looking for $600/mo and $2,000 DAS",               # a wish, not a quote
    "Is $600/mo with $2,000 DAS on MSRP $84,500 24/10k realistic?",
    "My current lease is $899/mo. New one: MSRP $84,500 24/10k $3,000 DAS",  # the old car's payment
    "MSRP $84,500 24/10k $655-$700/mo $3,000 DAS",                           # ranges
    "MSRP $84,500 to $88,000 24/10k $655/mo $3,000 DAS",
    "12% off MSRP = $74,360, 24/10k $655/mo $3,000 DAS",                     # the selling price
    "Signed for $75,000 MSRP $84,500 24/10k $655/mo $3,000 DAS",             # a number on each side of the label
    "They came down $2,000. MSRP $84,500 24/10k $655/mo",                    # a price cut, not a down payment
    "MSRP $84,500 24/10k $655/mo $1.900 DAS",                                # a typo, not $1.90
    "MSRP $84,500 24/10k $655/mo $3,000 DAS, 39 months also works",
    "MSRP $84,500 24 or 36 months, 10k miles, $655/mo $3,000 DAS",
    "MSRP $84,500 24/10k $655/mo DAS = $655 + $1,095 + $300",                # a sum, not $655
    "MSRP $84,500 72 months $1,400/mo $3,000 down"])                         # a loan
def test_numbers_that_are_not_a_clear_quote_are_refused(body):
    assert read_offers("GLE 450", body, GLE) == []


@pytest.mark.parametrize("title, body", [
    ("Deals", "GLE 450 MSRP $84,500 24/10k $655/mo\nMaserati Something $3,000 DAS"),   # unknown model, known make
    ("Deals", "GLE 450 24/10k $655/mo\nGLE 53 MSRP $98,000 $3,000 DAS"),               # two-digit AMG models
    ("Deals", "GLE 450 black: MSRP $84,500 24/10k\nGLE 450 white: $655/mo $3,000 DAS"),
    ("Deals", "GLE 450 MSRP $84,500 24/10k $655/mo\nS-Class $3,000 DAS"),                # a model without a number
    ("Deals", "X5 (BMW)\n$689/mo - X5 - MSRP $76,000 36/10k $2,900 DAS\n"               # the name mid-line
              "$655/mo - GLE 450 - MSRP $84,500 24/10k $3,000 DAS\n$700/mo - Q7"),
    ("Deals", "Wagon MSRP $70,000 24/10k $500/mo $2,000 DAS\nGLE 450 coming soon"),     # a car it cannot recognise
    ("X5 or GLE 450?", "MSRP $76,000 36/10k $689/mo $2,900 DAS")])                     # which of the two?
def test_numbers_of_two_cars_are_never_joined(title, body):
    assert read_offers(title, body, GLE) == []


@pytest.mark.parametrize("body", [
    "SOLD - GLE 450 black MSRP $84,500 24/10k $655/mo $3,000 DAS\nGLE 450 white MSRP $86,000 24/10k $675/mo $3,000 DAS",
    "GLE 450 white MSRP $86,000 24/10k $675/mo $3,000 DAS\nSOLD GLE 450 black MSRP $84,500 24/10k $655/mo $3,000 DAS",
    "GLE 450 black MSRP $84,500 24/10k $655/mo $3,000 DAS - sold\nGLE 450 white MSRP $86,000 24/10k $675/mo $3,000 DAS",
    "GLE 450 white MSRP $86,000 24/10k $675/mo $3,000 DAS\nSOLD: X5 MSRP $76,000 36/10k $689/mo $2,900 DAS"])
def test_sold_applies_only_to_its_own_line(body):
    assert [offer.msrp for offer in read_offers("Inventory", body, GLE)] == [86000]


def test_sold_on_a_line_by_itself_in_a_list_is_doubt():
    car = "GLE 450 {} MSRP $84,500 24/10k $655/mo $3,000 DAS"
    assert read_offers("Inventory", f"{car.format('black')}\nSOLD\n{car.format('white')}", GLE) == []


def test_a_comparison_on_the_same_line_does_not_hide_the_offer():
    assert one("GLE 450 MSRP $84,500 24/10k $655/mo $3,000 DAS, better than the X5 at $720/mo").monthly == 655


@pytest.mark.parametrize("text, miles", [
    ("Loaner with 4k miles, 24 months, 10k miles/year", 10000),
    ("Loaner with 4k miles, 24 months", None)])
def test_odometer_in_thousands_is_not_the_allowance(text, miles):
    assert one(f"{text}. MSRP $84,500 $655/mo $3,000 DAS").miles_per_year == miles


def test_title_fills_in_loaner_and_state_when_the_body_names_the_car():
    terms = one("GLE 450 MSRP $84,500 24/10k $655/mo $3,000 DAS", title="GLE 450 loaner in NJ")
    assert (terms.is_demo, terms.region) == (True, "NJ")


def test_mileage_in_capitals_is_not_michigan():
    assert one("MSRP $84,500 24/10K MI $655/mo $3,000 DAS").region is None


def test_not_including_tax_is_not_read_as_included():
    assert one("MSRP $84,500 24/10k $655/mo not including tax, $3,000 DAS").tax_included is False


def test_trim_words_and_plurals_still_name_the_car():
    assert one("GLE 450 AMG Line MSRP $84,500 24/10k $655/mo $3,000 DAS").monthly == 655
    assert one("MSRP $84,500 24/10k $655/mo $3,000 DAS", title="Two GLE 450s left").monthly == 655


def test_a_rounded_title_and_an_exact_post_are_one_offer():
    offer = one("GLE 450 ($71k MSRP) $611/mo, $611 DAS, 24/7.5k\nMSRP: $71,240\nMonthly: $611.42\n"
                "Due at signing: $611\nWith fleet it could have been about $560/mo.")
    assert (offer.msrp, offer.monthly, offer.due_at_signing) == (71240, 611.42, 611)
