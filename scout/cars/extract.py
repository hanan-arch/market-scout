"""Turn a free-text forum post into lease offers.

The rule that matters most: never mix the numbers of two cars. So the text is first cut
into one piece per car, and a piece only becomes an offer when every number in it is
stated once. Anything less certain returns nothing, and the report asks a human to look.

No arithmetic on prices happens here. That is score.py's job.
"""
import re
from dataclasses import dataclass


@dataclass
class LeaseTerms:
    msrp: float
    monthly: float
    term_months: int
    due_at_signing: float
    broker_fee: float = 0.0
    miles_per_year: int | None = None
    region: str | None = None
    is_demo: bool = False
    tax_included: bool | None = None    # None: the post does not say
    color: str | None = None            # shown to the reader, never used in the score
    incentives: str | None = None       # discounts the post names, which not everyone gets
    model: str | None = None            # which of the wanted names the numbers belong to
    msrp_estimated: bool = False        # the sticker price was assumed, not posted
    odometer_miles: int | None = None   # miles already on a demo or loaner
    discount_pct: float | None = None   # "12% off", as posted
    notes: str | None = None            # limits on who can take the deal, wanted equipment


LEASE_MONTHS = range(6, 49)


# --- Money -------------------------------------------------------------------------------

# $84,500 or $163K or 84500. A masked price ($84,XXX) must not match as "84", nor a typo ($1.900) as "1.9".
NOT_CUT = r"(?![\d,.]*[\dxX*#])"
DOLLARS = rf"\$\s*\d[\d,]*(?:\.\d{{1,2}})?(?:\s?k\b)?{NOT_CUT}"
PLAIN = rf"(?:\d{{1,3}}(?:,\d{{3}})+|\d{{3,}}|\d{{2,3}}(?:\.\d)?\s?k){NOT_CUT}(?!\s*(?:/|miles|mi\b|per\b|a\b))"
TAX = r"(?:\s*(?:\+|plus)\s*tax(?:es)?)?"
PER_MONTH = r"(?:(?:/|\bper |\ba )\s*mo(?:nth|s)?|/m)\b"

# Field: (label, smallest and largest believable value)
LABELS = {
    "msrp": (r"(?<!off )\bmsrp\b|(?<=off )msrp\b(?!\s*[:=(-])", (15_000, 500_000)),   # "12% off MSRP = $74,360"
    "monthly": (rf"(?:\bmonthly(?: payments?)?\b|\bpayment\b|{PER_MONTH})(?!\s*\(?eff)", (50, 9_000)),
    "due_at_signing": (r"\b(?:das|due at signing(?: \(das\))?|drive[ -]?offs?)\b(?: amount\b)?", (0, 60_000)),
    "down": (r"\bdown payment\b|\bdown(?=\s*:)|(?<=[\dk] )down\b(?! (?:to|from)\b)", (0, 60_000)),
    "broker_fee": (r"\b(?:broker|concierge)(?:'?s)?(?: fee)?\b", (0, 5_000)),
    # Amounts we do not use. They are read anyway, so that no other label can take their number.
    "ignored": (r"\b(?:sell(?:ing)?|sales?) price\b|\b(?:acquisition|acq|bank|doc|dealer|dmv|registration) fees?\b|"
                r"\b(?:rebates?|incentives?|loyalty|conquest|discount|residual|msds?|cap cost reduction)\b|"
                r"\b(?:first|1st) (?:month|payment)(?:'?s)?(?: payment)?\b|\btotal(?: cost| of payments)?\b(?! d)|"
                r"\beff(?:ective(?:ly)?)?\b(?: monthly)?(?: payment)?|\bcurrent(?:ly)?\b[^.\n$]{0,20}", (0, 500_000)),
}


def _amount(text):
    number = float(re.sub(r"[^\d.]", "", text))
    return number * 1000 if text.strip().lower().endswith("k") else number


def _tidy(text):
    """Same dash everywhere, no table bars, and no ranges or sums: "$655-$700/mo" is not one price."""
    text = re.sub(r"[~≈|]", " ", re.sub(r"[\u2013\u2014]", "-", text))

    def drop_range(match):
        low, high = _amount(match[1]), _amount(match[2])
        return " (range) " if low and 0.5 < high / low < 2 else match[0]     # "$84,500 - $3,000 DAS" is two prices

    number = r"\d[\d,]*(?:\.\d{1,2})?(?:k\b)?"
    text = re.sub(rf"\$\s*{number}(?:\s*\+\s*\$\s*{number})+", " (sum) ", text, flags=re.I)
    return re.sub(rf"(\$\s*{number})\s*(?:-|to|or)\s*(\$?\s*{number})", drop_range, text, flags=re.I)


def read_money(text):
    """Return {field: set of different values stated for it}.

    People write both "MSRP $80,000" and "$80,000 MSRP". Labels are read left to right and each number is
    used once, which settles "Monthly $599 DAS $1,900": the $599 is taken. With an unexplained number on
    both sides of a label, both are kept, and two different values mean the offer is refused.
    """
    found, used = {field: set() for field in LABELS}, set()
    labels = sorted(((match, field) for field, (pattern, _) in LABELS.items()
                     for match in re.finditer(pattern, text, re.I)), key=lambda pair: pair[0].start())
    for label, field in labels:
        low, high = LABELS[field][1]
        numbers = [number for number in _numbers_beside(text, label, field)
                   if number and number.start(1) not in used and low <= _amount(number[1]) <= high]
        if len(numbers) == 2 and _has_own_label(text, numbers[1]):
            numbers.pop()
        for number in numbers:
            used.add(number.start(1))
            found[field].add(_amount(number[1]))
    return found


def _numbers_beside(text, label, field):
    """The number just before a label and the one just after it, on the same line. Either can be None."""
    per_month = re.match(PER_MONTH, label[0], re.I)
    # "655/mo" is clear without a dollar sign. Elsewhere a bare number before a label could be anything.
    number = rf"{DOLLARS}|(?<![\w$,./])\d{{3,4}}" if per_month else DOLLARS
    line = text.rfind("\n", 0, label.start()) + 1
    before = re.compile(rf"({number}){TAX}[ \t]*$", re.I).search(text[:label.start()], line)
    after = re.compile(rf"[ \t]*(?:\([^)\d$\n]*\))?[ \t]*(?:[:=-]|of\b|is\b)?[ \t]*({DOLLARS}|{PLAIN})",
                       re.I).match(text, label.end())
    if re.compile(r"[ \t]*[:=]").match(text, label.end()):
        before = None                                   # "DAS: $3,000", whatever came before it
    if per_month:
        after = None
    elif after and field not in ("monthly", "ignored") and _is_per_month(text, after):
        after = None                                    # "DAS - $655/mo": that number is the monthly
    return before, after


def _is_per_month(text, number):
    return re.compile(rf"{TAX}\s*{PER_MONTH}", re.I).match(text, number.end())


def _has_own_label(text, number):
    """True for the $655 in "$3,000 DAS $655/mo": the next label explains it."""
    any_label = "|".join(pattern for pattern, _ in LABELS.values())
    return re.compile(rf"{TAX}\s*(?:{any_label})", re.I).match(text, number.end())


# --- Months and miles --------------------------------------------------------------------

def read_terms(text):
    """Return (set of lease lengths, set of yearly mileage allowances)."""
    short = re.findall(r"\b(\d{2})\s*(?:months?|mos?|m)?\s*/\s*(\d{1,2}(?:\.\d+)?)\s*k\b", text, re.I)     # 24/7.5k
    short += re.findall(r"\b(24|27|30|36|39|42|48)/(7\.5|10|12|15)\b(?![/.,]?\d|/)", text)                # 24/10
    months = {int(m) for m, _ in short}
    months |= {int(m) for m in re.findall(r"(?<![\d$,.])(\d{2})\s*-?\s*(?:months?|mos?)\b", text, re.I)}
    months |= {int(m) for m in re.findall(r"\b(?:term|months?)\s*[:=]\s*(\d{2})\b(?![,.]\d)", text, re.I)}
    # "24 or 36 months" offers a choice, so both count and the offer is refused
    for choice in re.findall(r"\b(\d{2})\s*(?:/|or|and|-|,)\s*(\d{2})\s*-?\s*mo", text, re.I):
        months |= {int(m) for m in choice}
    if short:
        return months, {int(float(miles) * 1000) for _, miles in short}

    # "4k miles" on a demo is its odometer, so a mileage that states its period always wins
    period = r"\s*(?:miles|mi)?\s*(?:/|per|a)\s*"
    yearly = {int(float(m) * 1000) for m in re.findall(rf"(\d{{1,2}}(?:\.\d+)?)\s*k{period}(?:yr|year)", text, re.I)}
    for number, unit in re.findall(
            r"(\d{1,2},\d{3}|\d{3,5})\s*(?:miles|mi)\s*(?:/|per|a)\s*(yr|year|mo)", text, re.I):
        yearly.add(int(number.replace(",", "")) * (12 if unit.lower() == "mo" else 1))
    for number in re.findall(r"\b(?:annual|yearly) (?:mileage|miles)\s*[:=]?\s*(\d{1,2},?\d{3})\b", text, re.I):
        yearly.add(int(number.replace(",", "")))
    if yearly or is_demo(text):
        return months, yearly
    return months, {int(float(m) * 1000) for m in re.findall(r"(\d{1,2}(?:\.\d+)?)\s*k\s*(?:miles|mi)\b", text, re.I)}


def read_tax(text):
    if re.search(r"(?:\+|plus|before|without|excluding|excl\.?|not incl\w*)\s*(?:sales\s*)?tax|pre-?tax|tax(?:es)? not",
                 text, re.I):
        return False
    if re.search(r"(?:incl(?:uding|udes|\.)?|with)\s*(?:sales\s*)?tax|tax(?:es)?\s*incl", text, re.I):
        return True
    return None


# --- Which car is this about? ------------------------------------------------------------

# Other cars, so their numbers are never taken for ours. Not a full list: a car missing from
# it still makes the numbers repeat or stay incomplete, which usually ends in "could not read".
# Any other make counts as another car too, which covers most models that are not listed.
MAKES = ("Acura", "Alfa", "Audi", "BMW", "Bentley", "Buick", "Cadillac", "Chevy", "Chevrolet", "Chrysler", "Dodge",
         "Fiat", "Ford", "Genesis", "GMC", "Honda", "Hyundai", "Infiniti", "Jaguar", "Jeep", "Kia", "Land Rover",
         "Lexus", "Lincoln", "Lucid", "Maserati", "Mazda", "Mercedes", "Mitsubishi", "Nissan", "Polestar", "Porsche",
         "Rivian", "Subaru", "Tesla", "Toyota", "Volkswagen", "VW", "Volvo")
OTHER_CARS = (
    r"(?:GL[ABCES]|EQ[BES]|[CEGS])[ -]?\d{3}\w?|(?:GL[ABCES]|[CEGS])[ -]?(?:43|53|63)|GL[ABCS]|EQ[BES]|"
    r"[A-Z]{1,3}-Class|AMG GT|X[1-7]|i[4X57]|[2-8]\d{2}[ix]|[1-8] series|M[2-8]|[MS]\d{3}[ix]|"
    r"(?:S?Q|RS?|SQ)[3-8]|A[3-8]|[RNGTLE][XSC][ -]?\d{3}\w?|Cayenne|Macan|Taycan|911 (?:Carrera|Turbo)|Model [3SXY]|"
    r"Cybertruck|e-tron|Panamera|Boxster|Cayman|Levante|Wagoneer|Yukon|Suburban|Sequoia|Sienna|Odyssey|"
    r"XC ?\d{2}|EX ?\d{2}|Defender|Range Rover|Discovery|MDX|RDX|TLX|Integra|QX ?\d{2}|GV ?\d{2}|G ?[789]0|"
    r"Escalade|Lyriq|Navigator|Aviator|Ioniq ?\d?|EV ?[69]|Telluride|Palisade|Tucson|Santa Fe|Sportage|"
    r"Civic|Accord|CR-?V|Pilot|Prologue|Camry|RAV ?4|Highlander|Tundra|Tacoma|4Runner|CX-?\d{1,2}|"
    r"Wrangler|Grand Cherokee|Gladiator|F-?150|Mach-?E|Bronco|Explorer|Blazer|Equinox|Silverado|Tahoe|"
    r"Tiguan|Atlas|ID\.? ?4|R1[ST]")


def car_pattern(name):
    """'GLE 450' matches 'GLE450', 'gle-450' and 'GLE 450s', but not 'GLE 450e'."""
    return r"(?<!\w)" + r"[\s-]*".join(re.escape(part) for part in name.split()) + r"s?(?!\w)"


def find_cars(text, wanted):
    """Return [(position, is it ours)] for every car named in the text."""
    makes = "|".join(make for make in MAKES if make.lower() not in wanted.make.lower())
    ours = "|".join(car_pattern(name) for name in (*wanted.variants, wanted.model))
    pattern = "|".join([*(f"(?P<variant{i}>{car_pattern(name)})" for i, name in enumerate(wanted.exclude)),
                        f"(?P<ours>{ours})", rf"(?<!\w)(?:{OTHER_CARS}|{makes})(?!\w)"])
    return [(match.start(), match.lastgroup == "ours") for match in re.finditer(pattern, text, re.I)]


def mentions(text, wanted):
    return any(ours for _, ours in find_cars(text, wanted))


def _has_terms(text):
    return any(read_money(text).values()) or any(read_terms(text))


def _pieces(title, body, wanted):
    """Cut the post into one piece of text per mention of our car. No pieces means: cannot tell."""
    title, text = _tidy(title), _tidy(body)
    cars, title_cars = find_cars(text, wanted), find_cars(title, wanted)
    title_is_ours = bool(title_cars) and all(ours for _, ours in title_cars)
    if not cars and title_is_ours:                      # "MSRP..." under a title naming the car
        return [f"{title}\n{text}"]
    if not any(ours for _, ours in cars):
        return []
    if len(cars) > 1 and re.search(r"^\W*sold\W*$", text, re.I | re.M):
        return []                                       # "SOLD" alone on a line: the car above, or the one below?

    cuts, previous = [], -1
    for position, _ in cars:
        line = text.rfind("\n", 0, position) + 1
        starts_line = line > previous                   # cut there, so "SOLD - GLE 450" stays with its own car
        if len(cars) > 1 and starts_line and _has_terms(text[line:position]):
            return []                                   # "$655/mo - GLE 450 - MSRP...": the name is mid-line
        cuts.append(line if starts_line else position)
        previous = position
    if _has_terms(text[:cuts[0]]):                      # numbers on the lines above the first name
        only_ours = title_is_ours and all(ours for _, ours in cars)
        return [text] if only_ours and (len(cars) == 1 or not _has_terms(text[cuts[0]:])) else []
    if len(cars) == 1:
        return [text]
    return [text[start:end] for (_, ours), start, end in zip(cars, cuts, [*cuts[1:], len(text)], strict=True) if ours]


# --- Public functions --------------------------------------------------------------------

# MI after a mileage is "miles", not Michigan
STATES = r"AZ|CA|CO|CT|DE|FL|GA|IL|MA|MD|(?<!\d )(?<!\d[kK] )MI|MN|NC|NH|NJ|NV|NY|OH|PA|RI|TN|TX|VA|WA"
ONE_PAY = r"\b(?:one|single|1)[ -]?pay\b|\bpre-?paid\b"

# Numbers someone hopes for, or a price partly paid with the old car
NOT_A_QUOTE = (r"\b(?:looking|hoping|aiming|trying|target|budget|goal)\b[^.\n$]{0,40}\$|"
               r"\b(?:realistic|doable|achievable|attainable)\b|"
               r"\$[\d,.]+k?\s*(?:\w+ )?(?:trade|equity)|\b(?:trade|equity)\b[^.\n$]{0,20}\$")


# "With fleet it could have been $585/mo" is not this deal's price
HYPOTHETICAL = r"[^.\n]*\b(?:could|would) have been\b[^\n]*?(?:\.(?!\d)|$)"


def _same_amount(values, rounding):
    """A title says "$76k" or "$631" and the post "$76,085" or "$631.16": one number, so keep the exact one."""
    if len(values) < 2 or max(values) - min(values) >= rounding:
        return values
    return {max(values, key=lambda value: (value % 1000 != 0, value % 1 != 0))}


def read_offer(text):
    """One car's text in, LeaseTerms out. None when a number is missing or stated twice differently."""
    text = re.sub(HYPOTHETICAL, " ", _tidy(text), flags=re.I | re.M)
    if re.search(NOT_A_QUOTE, text, re.I):
        return None
    money, (months, miles) = read_money(text), read_terms(text)
    due = money["due_at_signing"]
    due = due | (money["down"] - {0}) if due else money["down"]      # "$0 down, $3,000 DAS" means $3,000 is due
    money["msrp"] = _same_amount(money["msrp"], 500)
    money["monthly"], due = _same_amount(money["monthly"], 1), _same_amount(due, 1)
    required = [money["msrp"], money["monthly"], due, months]
    if any(len(values) != 1 for values in required) or len(money["broker_fee"]) > 1 or len(miles) > 1:
        return None
    monthly, due, term = money["monthly"].pop(), due.pop(), months.pop()
    if term not in LEASE_MONTHS:
        return None                                     # 60 or 72 months is a loan
    if re.search(ONE_PAY, text, re.I) and due > monthly * term / 2:
        return None                                     # the monthly is the same money as the one payment
    return LeaseTerms(
        msrp=money["msrp"].pop(), monthly=monthly, term_months=term, due_at_signing=due,
        broker_fee=money["broker_fee"].pop() if money["broker_fee"] else 0.0,
        miles_per_year=miles.pop() if miles else None, region=read_region(text),
        is_demo=is_demo(text), tax_included=read_tax(text),
        color=read_color(text), incentives=read_incentives(text))


def read_offers(title, body, wanted):
    """Every complete offer for the wanted car in one post."""
    offers = []
    for piece in _pieces(title, body, wanted):
        offer = None if is_sold(piece) else read_offer(piece)
        if offer:
            offer.is_demo = offer.is_demo or is_demo(title)
            offer.region = offer.region or read_region(title)
            offer.color = offer.color or read_color(title)
            offer.incentives = offer.incentives or read_incentives(title)
            offer.model = next((name for name in wanted.variants
                                if re.search(car_pattern(name), f"{piece}", re.I)), wanted.model)
            offer.odometer_miles = read_odometer(piece) if offer.is_demo else None
            offer.discount_pct = read_discount(piece)
            offer.notes = read_notes(f"{title}\n{body}", piece, wanted.wanted_words)
            if offer not in offers:
                offers.append(offer)
    return offers


def read_region(text):
    state = re.search(rf"\b(?:{STATES})\b", text)
    return state[0] if state else None


COLOR = r"(?:black|white|gr[ae]y|silver|blue|green|red|brown|beige|tan|cognac|burgundy|orange)"


def read_color(text):
    """"black on tan" or "Green". Not "Black Friday" or "white glove delivery"."""
    color = re.search(rf"\b{COLOR}\b(?! friday| glove| label)(?:\s*(?:on|over|/)\s*{COLOR}\b)?", text, re.I)
    return " ".join(color[0].lower().split()) if color else None


INCENTIVES = {"Fleet": r"fleet", "Conquest": r"conquest", "Loyalty": r"loyalty", "AAA": r"aaa", "Costco": r"costco",
              "Sam's Club": r"sam'?s club", "USAA": r"usaa", "Military": r"military",
              "College grad": r"college grad\w*", "Employer": r"employer|affinity", "Tier 1 credit": r"tier (?:1|one)"}


def read_incentives(text):
    """The discounts a post names, unless it says "no loyalty needed"."""
    named = [name for name, pattern in INCENTIVES.items()
             if re.search(rf"(?<!\bno )(?<!\bwithout )\b(?:{pattern})\b", text, re.I)]
    return ", ".join(named) or None


RESTRICTIONS = (r"\b(?:in[- ]store |local )?pick[- ]?up only\b|\b(?:[A-Z]{2}|[Ll]ocal) residents? only\b|"
                r"\bno (?:shipping|out[- ]of[- ]state)\b")


def read_notes(post, piece, wanted_words):
    """Limits written anywhere in the post, and wanted equipment written beside this car."""
    limits = re.findall(RESTRICTIONS, post, re.I)
    equipment = [word for word in wanted_words if word.lower() in piece.lower()]
    return ", ".join(dict.fromkeys([*limits, *equipment])) or None


def read_odometer(text):
    """"Loaner, 3,200 miles", not "10,000 miles a year"."""
    found = re.findall(r"(?<![\d$,./])(\d{1,2}(?:\.\d)?\s?k|\d{1,2},\d{3}|\d{2,5})\s*(?:miles|mi)\b"
                       r"(?!\s*(?:/|per\b|a\b|each\b))", text, re.I)
    values = {int(_amount(number)) for number in found}
    return values.pop() if len(values) == 1 else None


def read_discount(text):
    values = set(re.findall(r"(\d{1,2}(?:\.\d+)?)\s*%\s*off\b", text, re.I))
    return float(values.pop()) if len(values) == 1 else None


def is_demo(text):
    return bool(re.search(r"\b(demo|loaner)s?\b", text, re.I))


def is_sold(text):
    # "sold" in lower case is usually a story ("the dealer sold me..."), not a status
    return bool(re.search(r"\bSOLD\b", text) or re.search(
        r"no longer available|\b(?:deal|offer) (?:is |has )?(?:expired|dead|gone)\b|[\[(]sold[\])]|[-:,.*]\s*sold\W*$",
        text, re.I | re.M))


def all_sold(title, body, wanted):
    """True when nothing for the wanted car is left. One sold car in a list does not hide the others."""
    if is_sold(title) and all(ours for _, ours in find_cars(title, wanted)):
        return True
    pieces = _pieces(title, body, wanted)
    return bool(pieces) and all(is_sold(piece) for piece in pieces)


def is_transfer(text):
    """Someone handing over the rest of their lease. Not comparable with a new one."""
    return bool(re.search(r"lease\s+(?:transfer|take ?over|swap|assumption)|(?:take ?over|assume) (?:my|this|the) lease"
                          r"|\b(?:mo|mos|months?|payments?)\s+(?:left|remaining)", text, re.I))


def has_numbers(text):
    return bool(re.search(rf"\$\s*\d|\bmsrp\b|\bdas\b|{ONE_PAY}|\d\s*/\s*\d+(?:\.\d)?k", text, re.I))
