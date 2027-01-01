"""Put every lease on one scale, then check it against what the person asked for.

effective monthly = (monthly x term + due at signing + broker fee) / term
effective %       = effective monthly / MSRP

The % is what makes a $700 lease on a $95K car comparable to a $600 lease on a $70K one.
"""
from scout.cars.extract import LeaseTerms
from scout.core.message import Check


def effective_monthly(terms):
    total = terms.monthly * terms.term_months + terms.due_at_signing + terms.broker_fee
    return round(total / terms.term_months, 2)


def effective_pct(terms):
    return round(100 * effective_monthly(terms) / terms.msrp, 3)


def checks(terms, criteria):
    """Every question worth asking about an offer. A fail means it is not what the person asked for."""
    monthly, pct = effective_monthly(terms), effective_pct(terms)
    miles = f"{terms.miles_per_year:,} miles a year" if terms.miles_per_year else "mileage not stated"
    found = []

    def add(name, status, note):
        found.append(Check(name, status, note))

    if terms.is_demo:
        used = f", {terms.odometer_miles:,} miles on it" if terms.odometer_miles else ""
        add("New or demo", "warn" if criteria.allow_demo else "fail", f"demo or loaner{used}")
    else:
        add("New or demo", "pass", "nothing says demo or loaner")
    if criteria.regions:
        add("State", "pass" if terms.region in criteria.regions else "fail", f"region {terms.region or 'not stated'}")
    else:
        add("State", "pass" if terms.region else "unknown", terms.region or "not stated, ask if they deliver")
    if criteria.min_miles_per_year and (terms.miles_per_year or 0) < criteria.min_miles_per_year:
        add("Miles", "fail", miles)
    else:
        add("Miles", "pass" if terms.miles_per_year else "unknown", miles)
    if criteria.max_monthly and monthly > criteria.max_monthly:
        add("Budget", "fail", f"${monthly:,.0f} a month all-in is over budget")
    else:
        add("Budget", "pass", f"${monthly:,.0f} a month all-in" + ("" if criteria.max_monthly else ", no limit set"))
    if pct > criteria.max_effective_pct:
        add("Price for the car", "fail", f"{pct:.2f}% of MSRP is above {criteria.max_effective_pct:.2f}%")
    else:
        add("Price for the car", "pass", f"{pct:.2f}% of MSRP")
    higher = "not included, so the real cost is higher"
    if terms.tax_included is False and criteria.tax_rate:      # tax on the payments only, as a rough guide
        taxed = pct + 100 * terms.monthly * criteria.tax_rate / terms.msrp
        higher = f"not included, about {taxed:.2f}% of MSRP with {criteria.tax_rate:.1%} tax on the payments"
    add("Tax", *{True: ("pass", "included"), False: ("warn", higher),
                 None: ("unknown", "not stated, ask if it is included")}[terms.tax_included])
    add("Broker fee", *(("pass", f"${terms.broker_fee:,.0f}, counted") if terms.broker_fee
                        else ("unknown", "none mentioned, ask if there is one")))
    add("Incentives", *(("warn", f"{terms.incentives} mentioned, check that you qualify") if terms.incentives
                        else ("unknown", "none mentioned, ask which ones the price assumes")))
    if terms.msrp_estimated:
        add("MSRP", "warn", f"${terms.msrp:,.0f} is an estimate, so the % is too. Ask for the sticker")
    if terms.notes:
        add("Notes", "warn", terms.notes)
    return found


def judge(terms, criteria):
    """Return (verdict, reason). Verdict is standout, match, look (wanted color or equipment) or skip."""
    failed = [check for check in checks(terms, criteria) if check.status == "fail"]
    wanted = special(terms, criteria)
    if wanted and [check.name for check in failed] == ["Price for the car"]:
        return "look", f"{failed[0].note}, but it has {wanted}"
    if failed:
        return "skip", failed[0].note
    pct = effective_pct(terms)
    if pct <= criteria.standout_pct and not terms.msrp_estimated:      # never on a guessed sticker
        return "standout", f"{pct:.2f}% of MSRP beats the {criteria.standout_pct:.2f}% benchmark"
    return "match", f"{pct:.2f}% of MSRP"


def special(terms, criteria):
    """The wanted color or equipment this offer has, or None."""
    color = next((c for c in criteria.wanted_colors if c.lower() in (terms.color or "").lower()), None)
    word = next((w for w in criteria.wanted_words if w.lower() in (terms.notes or "").lower()), None)
    return color or word


def against_benchmark(terms, criteria):
    """The same car at the benchmark price, as a difference in dollars a month."""
    gap = effective_monthly(terms) - criteria.standout_pct / 100 * terms.msrp
    text = f"${abs(gap):,.0f} a month {'above' if gap > 0 else 'below'} the {criteria.standout_pct:.2f}% benchmark"
    if criteria.benchmark and terms.model and terms.model != criteria.model:
        # another version of the car: also compare dollars with the signed deal on the main one
        signed = LeaseTerms(**criteria.benchmark)
        gap = effective_monthly(terms) - effective_monthly(signed)
        text += (f", and ${abs(gap):,.0f} a month {'above' if gap > 0 else 'below'} the benchmark {criteria.model} "
                 f"(${effective_monthly(signed):,.0f} all-in)")
    return text
