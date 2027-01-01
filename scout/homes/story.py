"""The numbers in words: what speaks for a deal, what speaks against it, and what to ask.

Every sentence comes from one rule, so the same building always reads the same way.
"""
from scout.core.report import money, percent

HIGH_RENT = 1.15        # a posted rent this far above our market estimate needs proof


def rent_looks_high(d):
    return not d["rent_is_assumed"] and d["current_rent"] > d["market_rent"] * HIGH_RENT


def upside_warning(d):
    """The max offer counts on raising rents, and we never saw today's rent."""
    if d["max_offer"] and d["counts_on_upside"] and d["rent_is_assumed"]:
        return "Upside rests on an assumed rent"
    return None


def per_month(amount):
    return f"{money(abs(amount))} a month"


def summary(d, facts):
    """The deal in a few sentences. What we do not know is said, never guessed."""
    built = f" built in {facts['year_built']}" if facts.get("year_built") else ""
    beds = f", {facts['beds']} bedrooms" if facts.get("beds") else ""
    listed = f", on the market {d['days_listed']} days" if d["days_listed"] is not None else ""
    cut = f", price cut {percent(d['price_cut_pct'])}" if d["price_cut_pct"] > 0 else ""
    text = [f"{d['units']}-unit building{built}{beds}{listed}{cut}."]
    condition = (facts.get("condition") or "").split(":")[0].strip().lower()
    text.append(f"Photos: {condition}." if condition else "Condition not checked.")
    if facts.get("says_work"):
        text.append(f'On the work, the listing says: "{facts["says_work"]}"')
    if facts.get("bought_on"):
        price = f" for {money(facts['bought_price'])}" if facts.get("bought_price") else ", price not on record"
        text.append(f"Last sold {facts['bought_on']:%B %Y}{price}.")
    else:
        text.append("Last sale date and price: not known.")
    rent = money(d["current_rent"])
    text.append(f"No rent is posted, so we assume {rent} a month." if d["rent_is_assumed"]
                else f"Rent today is {rent} a month.")
    if facts.get("says_tenants"):
        text.append(f'On tenants, the listing says: "{facts["says_tenants"]}"')
    else:
        text.append("Vacancy: not known.")
    return " ".join(text)


def speaks_for(d):
    points = []
    if d["cash_flow_at_ask"] > 0:
        points.append(f"Even at the asking price it leaves about {per_month(d['cash_flow_at_ask'])} after the mortgage")
    if d["yearly_return_at_max"] is not None and d["yearly_return_at_max_if_flat"] > d["index_return"]:
        points.append(f"At our max it beats an index fund even if prices stay flat: "
                      f"{percent(d['yearly_return_at_max_if_flat'])} a year")
    if d["price_cut_pct"] > 0:
        points.append(f"The seller already came down {percent(d['price_cut_pct'])}")
    if (d["days_listed"] or 0) >= d["seller_waiting_days"]:
        points.append(f"{d['days_listed']} days on the market, so there is room to talk")
    if not d["rent_is_assumed"] and not d["is_rent_controlled"] and d["market_rent"] > d["current_rent"] * 1.1:
        points.append(f"Rents look {percent(d['market_rent'] / d['current_rent'] - 1, 0)} below market: about "
                      f"{money((d['market_rent'] - d['current_rent']) * 12)} a year to gain")
    if d["units"] <= 4:
        points.append(f"{d['units']} units: a home loan, not a commercial one")
    if not d["landlord_pays_heat"]:
        points.append("Tenants pay their own heat")
    return points


def speaks_against(d):
    points = []
    if rent_looks_high(d):
        points.append(f"The posted rent is {percent(d['current_rent'] / d['market_rent'] - 1, 0)} above our market "
                      "estimate: ask for the rent roll")
    if d["max_offer"] == 0:
        points.append("No price works at these rents")
    elif d["cash_flow_at_max"] <= 0:
        points.append(f"Even at our max it loses about {per_month(d['cash_flow_at_max'])} until the rents go up")
    if d["cash_flow_at_ask"] <= 0:
        points.append(f"At the asking price it loses about {per_month(d['cash_flow_at_ask'])} after the mortgage")
    if d["yearly_return_at_ask"] <= d["index_return"]:
        points.append("At the asking price it does not beat an index fund: "
                      f"{percent(d['yearly_return_at_ask'])} a year against {percent(d['index_return'])}")
    elif d["yearly_return_at_ask_if_flat"] <= d["index_return"]:
        points.append("At the asking price it only beats an index fund if prices keep rising")
    if d["is_rent_controlled"] and d["rent_resets_when_empty"]:
        points.append("Rent control: yearly increases are limited, and rent resets only when a tenant leaves")
    elif d["is_rent_controlled"]:
        points.append("Rent control: we count no increase, and no full offer before seeing the registered rents")
    if d["rent_is_assumed"]:
        points.append("The rents are our guess until we see the rent roll")
    if d["counts_on_upside"]:
        points.append(f"Our max counts on raising rents after about {money(d['renovation'])} of work")
    if d["annual_tax"] is None:
        points.append(f"No tax bill found: we used {money(d['tax_used'])} a year, usual for the town")
    elif d["tax_is_estimated"]:
        points.append(f"The tax bill of {money(d['annual_tax'])} looks partial: "
                      f"we used {money(d['tax_used'])}, usual for the town")
    return points


def questions(d):
    """What to ask the broker. Short on purpose: the three that change the number come first."""
    if d["rent_is_assumed"]:
        rent_ask = "The rent roll: bedrooms, rent and lease end for each unit"
    elif rent_looks_high(d):
        rent_ask = "The rent roll and leases: the posted rent is well above what the town usually pays"
    else:
        rent_ask = "Copies of the current leases"
    asks = [rent_ask,
            "The latest property tax bill",
            "The certificate of occupancy, for the legal number of units"]
    if d["is_rent_controlled"]:
        asks.append("The registered rent of each unit")
    if d["landlord_pays_heat"]:
        asks.append("Who pays for heat and water, with 12 months of bills")
    asks.append("The age of the roof, boiler and wiring, and any open violations")
    return asks


def draft(d):
    """A first message to the broker, to copy. The program never sends it."""
    asks = "\n".join(f"- {ask}" for ask in questions(d)[:3])
    return (f"Hi, I am interested in {d['address']}, {d['city']}. Before a visit, could you send:\n{asks}\n"
            "and anything else you have on the building? Thank you.")


def options(d):
    """(what we could do, the most to pay, what it means)."""
    rows = [("Keep it as it is", d["max_as_it_is"], "Meets every return target at today's rents")]
    if d["max_if_renovated"] is not None and d["max_if_renovated"] > d["max_as_it_is"] and d["renovation"] > 0:
        rows.append(("Renovate and raise rents", d["max_if_renovated"],
                     f"About {money(d['renovation'])} of work. We pay for half of this gain at most"))
    rows.append(("Pay the asking price", d["asking_price"],
                 f"{'Leaves' if d['cash_flow_at_ask'] > 0 else 'Loses'} {per_month(d['cash_flow_at_ask'])}"))
    if d["max_offer"] and d["max_offer"] < d["asking_price"]:
        gap = d["asking_price"] - d["max_offer"]
        rows.append(("Wait for a price cut", d["max_offer"],
                     f"The price has to drop {money(gap)}, or {percent(gap / d['asking_price'], 0)}"))
    return rows
