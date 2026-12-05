"""Number parsing, normalisation and equality (TRD §7.4).

A4 Verifier uses this to decide whether two sources state the same figure (a fact is
**Confirmed**, FR-BAR-04) or different ones (**Figures differ**, FR-BAR-05), so the rule that
matters here is: *two different figures are never treated as equal.* Where a text is not clearly
a figure (an unknown unit, a malformed number, a bound against an exact value) the answer is
`UNKNOWN`, never `AGREE`.

What is parsed (`parse_quantity` for one whole text, `find_quantities` for every figure in free
text):

- digits with Western (`1,200,000`) or Indian (`12,00,000`) grouping and decimals (`1.2`);
  anything else with commas (`1,5`, `1,2,3`) is ambiguous and is skipped, not guessed;
- scales: thousand, million, billion, trillion; `k`, `m`, `b` glued to the number (`5m`);
  `mn`, `mln`, `bn`, `bln`, `tn`, `trn`; Indian `lakh`, `crore`, `cr`, `lakh crore`;
- currencies: `$`, `US$`, `A$`, `C$`, `NZ$`, `HK$`, `S$`, `€`, `£`, `₹`, `Rs`, ISO codes, and the
  words dollars, euros, rupees, yen, yuan. Each is its own unit: nothing is converted;
- percentages (`%`, percent, per cent), percentage points (`pp`) and basis points (`bps`) are
  three different units;
- a short table of count and measure words (`parameters`, `tokens`, `users`, `kg`, ...), so
  "7 billion parameters" is `(7e9, "parameters")`;
- ranges (`8-10`, `8 to 10`, `between 8 and 10`, `$8-10 million`);
- qualifiers: about, nearly and similar are `APPROX` (compared as the figure stated); over,
  more than, at least, `5,000+` are `AT_LEAST`; under, up to, fewer than are `AT_MOST`.

Not parsed: number words ("two million", "half a million"), European decimal commas, dates,
and currency symbols that are ambiguous (`¥`).

**Equality (§7.4).** Every figure carries the precision it was written with: the place value of
its last digit, scaled (`1.2 billion` is exact to 10^8; `1,203,000,000` to 1). Two figures are
equal when they are the same after rounding both to the *coarser* of the two precisions (half
away from zero): `1.2 billion` = `1,203,000,000`, `1.2 billion` != `1.3 billion`. `compare` then
answers `AGREE`, `DIFFER` or `UNKNOWN`:

- different units (or one without a unit) -> `UNKNOWN`;
- both plain figures -> `AGREE` if equal as above, else `DIFFER`;
- two ranges -> `AGREE` if both ends are equal, else `DIFFER`;
- two bounds in the same direction -> `AGREE` only if their limits are exactly equal (a limit
  is not a rounded measurement) and both include it or both exclude it, else `UNKNOWN`;
- a range or a bound (`over 5 million`) against anything else is an interval of possible
  values: intervals that cannot overlap -> `DIFFER`, otherwise `UNKNOWN` (they do not
  contradict each other, but they do not confirm each other either); two bounds in the same
  direction agree only when their limits are exactly equal.

A4 labels a fact `confirmed` only on `AGREE`, and `figures_differ` only on `DIFFER`.
Numbers are exact (`Fraction`) inside; `Quantity.value` gives the float the schema stores.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
from math import floor

__all__ = [
    "Comparison",
    "Qualifier",
    "Quantity",
    "compare",
    "find_quantities",
    "parse_quantity",
    "quantities_equal",
]

_HALF = Fraction(1, 2)
_MAX_DIGITS = 30


class Qualifier(StrEnum):
    EXACT = "exact"
    APPROX = "approx"
    AT_LEAST = "at_least"
    AT_MOST = "at_most"


class Comparison(StrEnum):
    AGREE = "agree"
    DIFFER = "differ"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Quantity:
    """One figure: its exact value (or the ends of a range), unit and written precision.

    `low_step` and `high_step` are the place value of the last written digit, in the unit's base
    (so `1.2 billion` has step 10^8). For a single figure `low == high`. `inclusive` tells a
    bound that includes its limit ("at least", "up to", `5,000+`) from one that excludes it
    ("over", "under").
    """

    low: Fraction
    high: Fraction
    low_step: Fraction
    high_step: Fraction
    unit: str | None
    qualifier: Qualifier = Qualifier.EXACT
    is_range: bool = False
    inclusive: bool = False

    @property
    def value(self) -> float | None:
        """The figure as the float the Fact schema stores; `None` for a range."""
        return None if self.is_range else float(self.low)


# ---- tables ---------------------------------------------------------------------------------

_SCALES: dict[str, int] = {
    "thousand": 10**3,
    "k": 10**3,
    "million": 10**6,
    "mn": 10**6,
    "mln": 10**6,
    "m": 10**6,
    "billion": 10**9,
    "bn": 10**9,
    "bln": 10**9,
    "b": 10**9,
    "trillion": 10**12,
    "tn": 10**12,
    "trn": 10**12,
    "lakh": 10**5,
    "lakhs": 10**5,
    "lac": 10**5,
    "lacs": 10**5,
    "crore": 10**7,
    "crores": 10**7,
    "cr": 10**7,
    "lakh crore": 10**12,
    "lakh crores": 10**12,
}

# Prefix symbols and codes -> unit. Keys are upper case; a trailing "." is dropped before lookup.
_CURRENCY_PREFIXES: dict[str, str] = {
    "US$": "USD",
    "NZ$": "NZD",
    "HK$": "HKD",
    "A$": "AUD",
    "C$": "CAD",
    "S$": "SGD",
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    "RS": "INR",
    "USD": "USD",
    "EUR": "EUR",
    "GBP": "GBP",
    "INR": "INR",
    "JPY": "JPY",
    "CNY": "CNY",
    "AUD": "AUD",
    "CAD": "CAD",
    "CHF": "CHF",
    "SGD": "SGD",
    "AED": "AED",
}

# Words and signs after the number -> unit.
_POSTFIXES: dict[str, str] = {
    "%": "%",
    "percent": "%",
    "per cent": "%",
    "percentage points": "pp",
    "percentage point": "pp",
    "ppts": "pp",
    "ppt": "pp",
    "pp": "pp",
    "basis points": "bps",
    "basis point": "bps",
    "bps": "bps",
    "dollars": "USD",
    "dollar": "USD",
    "usd": "USD",
    "euros": "EUR",
    "euro": "EUR",
    "eur": "EUR",
    "rupees": "INR",
    "rupee": "INR",
    "inr": "INR",
    "gbp": "GBP",
    "yen": "JPY",
    "jpy": "JPY",
    "yuan": "CNY",
    "cny": "CNY",
    "parameters": "parameters",
    "parameter": "parameters",
    "tokens": "tokens",
    "token": "tokens",
    "users": "users",
    "user": "users",
    "people": "people",
    "employees": "employees",
    "employee": "employees",
    "jobs": "jobs",
    "job": "jobs",
    "subscribers": "subscribers",
    "downloads": "downloads",
    "vehicles": "vehicles",
    "units": "units",
    "barrels": "barrels",
    "barrel": "barrels",
    "tonnes": "tonnes",
    "tonne": "tonnes",
    "tons": "tons",
    "ton": "tons",
    "kg": "kg",
    "km": "km",
    "miles": "miles",
    "mile": "miles",
    "acres": "acres",
    "hectares": "hectares",
    "mw": "MW",
    "gw": "GW",
}

_APPROX = r"about|around|approximately|approx\.?|roughly|nearly|almost|circa|some|~|≈"
_AT_LEAST = r"over|more\s+than|above|exceeding|at\s+least|upwards?\s+of|in\s+excess\s+of|≥|>=?"
_AT_MOST = (
    r"under|less\s+than|below|fewer\s+than|at\s+most|up\s+to|no\s+more\s+than|as\s+many\s+as"
    r"|≤|<=?"
)


def _alternation(words: list[str]) -> str:
    """A regex alternation of `words`, longest first so "lakh crore" wins over "lakh"."""
    ordered = sorted(words, key=len, reverse=True)
    return "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in ordered)


_SCALE_WORDS = _alternation([k for k in _SCALES if len(k) > 1])
_PREFIXES = _alternation([k for k in _CURRENCY_PREFIXES if k != "RS"]) + r"|Rs\.?"
_POSTFIX_WORDS = _alternation(list(_POSTFIXES))
# Units that belong to the figure: dropping one changes the quantity ("5" is not "5 km").
_MEASURE_UNITS = {"kg", "km", "miles", "acres", "hectares", "tonnes", "tons", "barrels", "MW", "GW"}
_FIGURE_UNITS = {*_CURRENCY_PREFIXES.values(), "%", "pp", "bps", *_MEASURE_UNITS}

_NUMBER = r"\d+(?:,\d+)*(?:\.\d+)?"
_MINUS = chr(0x2212)  # MINUS SIGN
_EN_DASH = chr(0x2013)
_EM_DASH = chr(0x2014)


def _atom(n: str) -> str:
    """One figure with its optional sign, currency, scale, unit and `+`; group names end in `n`."""
    return rf"""
    (?P<a{n}>
      (?P<sign{n}>[-{_MINUS}])?
      (?:(?P<pre{n}>{_PREFIXES})\s*)?
      (?P<num{n}>{_NUMBER})
      (?P<scale{n}>\s*(?:{_SCALE_WORDS})(?!\w)|[kmb](?!\w))?
      (?P<post{n}>\s*(?:{_POSTFIX_WORDS})(?!\w))?
      (?P<plus{n}>\+)?
      (?!\w)(?![.,]\d)
    )
    """


_PATTERN = re.compile(
    rf"""
    (?<![\w.,\-{_EN_DASH}{_MINUS}])
    (?P<between>between\s+)?
    (?:(?P<qual>{_APPROX}|{_AT_LEAST}|{_AT_MOST})\s*)?
    {_atom("1")}
    (?:
      (?P<sep>\s*[-{_EN_DASH}{_EM_DASH}]\s*|\s+to\s+|\s+and\s+)
      {_atom("2")}
    )?
    """,
    re.IGNORECASE | re.VERBOSE,
)

_WESTERN = re.compile(r"\d{1,3}(?:,\d{3})+")
_INDIAN = re.compile(r"\d{1,2}(?:,\d{2})*,\d{3}")
_FROM = re.compile(r"\bfrom\s+$", re.IGNORECASE)
_APPROX_RE = re.compile(_APPROX, re.IGNORECASE)
_AT_LEAST_RE = re.compile(_AT_LEAST, re.IGNORECASE)
# Bounds that include their limit; the others ("over", "under", ...) exclude it.
_INCLUSIVE_RE = re.compile(
    r"at\s+least|upwards?\s+of|≥|>=|up\s+to|at\s+most|no\s+more\s+than|as\s+many\s+as"
    r"|≤|<=",
    re.IGNORECASE,
)


# Number words matched by stem and suffix, not as a fixed list, so every form is caught.
_TEENS = r"(?:thir|four|fif|six|seven|eigh|nine)teen"
_TENS = r"(?:twen|thir|for|fif|six|seven|eigh|nine)t"
_WORD_SCALES = r"(?:hundred|thousand|million|billion|trillion|lakh|crore|dozen)"
_NUMBER_WORDS = "|".join(
    (
        # Cardinals and their plurals ("two", "tens", "thousands", "eighties").
        rf"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|{_TEENS}"
        rf"|{_WORD_SCALES})s?",
        rf"{_TENS}(?:y|ies)",
        # Ordinals, by suffix ("eleventh", "hundredth", "twentieth", "thirds").
        r"(?:first|second|third|fifth|eighth|ninth|twelfth)s?",
        rf"(?:four|six|seven|ten|eleven|{_TEENS}|{_WORD_SCALES}|zero)ths?",
        rf"{_TENS}ieths?",
        # Multipliers and fractions ("doubling", "triples", "quadrupled", "tenfold", "halved").
        r"doubl\w*|tripl\w*|quadrupl\w*|quintupl\w*|sextupl\w*|septupl\w*|octupl\w*|\w+fold",
        r"twice|thrice",
        r"half|halv\w*",
    )
)
_NUMBER_WORD = re.compile(rf"\b(?:{_NUMBER_WORDS})\b", re.IGNORECASE)
_SCALE_WORD = re.compile(_WORD_SCALES, re.IGNORECASE)
_SCALE_BEFORE = re.compile(
    r"(?:\d|\b(?:hundred|thousand|million|billion|trillion|lakh|lakhs))[\s-]*$", re.IGNORECASE
)
_WORD_FIGURE_JOINERS = {" ", "-", "\u2013", "\u2014", " and ", " to "}


# ---- parsing --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Atom:
    value: Fraction
    step: Fraction
    scale: int | None
    unit: str | None


def _read_number(text: str) -> tuple[Fraction, Fraction] | None:
    """The value and written precision of digits like `1,203.5`.

    `None` if the commas do not form Western or Indian grouping, or the number is absurdly long.
    """
    whole, _, decimals = text.partition(".")
    if "," in whole and not (_WESTERN.fullmatch(whole) or _INDIAN.fullmatch(whole)):
        return None
    digits = whole.replace(",", "")
    if len(digits) > _MAX_DIGITS or len(decimals) > _MAX_DIGITS:
        return None
    value = Fraction(f"{digits}.{decimals}" if decimals else digits)
    return value, Fraction(1, 10 ** len(decimals))


def _read_atom(match: re.Match[str], n: str) -> _Atom | None:
    number = _read_number(match.group(f"num{n}"))
    if number is None:
        return None
    value, step = number
    pre = match.group(f"pre{n}")
    post = match.group(f"post{n}")
    unit_pre = _CURRENCY_PREFIXES[pre.upper().rstrip(".")] if pre else None
    unit_post = _POSTFIXES[re.sub(r"\s+", " ", post.strip().lower())] if post else None
    if unit_pre and unit_post and unit_pre != unit_post:
        return None
    scale_text = match.group(f"scale{n}")
    scale = _SCALES[re.sub(r"\s+", " ", scale_text.strip().lower())] if scale_text else None
    if scale:
        value, step = value * scale, step * scale
    if match.group(f"sign{n}"):
        value = -value
    return _Atom(value, step, scale, unit_pre or unit_post)


def _qualifier(match: re.Match[str]) -> Qualifier:
    word = match.group("qual")
    if word is None:
        return Qualifier.EXACT
    if _AT_LEAST_RE.fullmatch(word):
        return Qualifier.AT_LEAST
    if _APPROX_RE.fullmatch(word):
        return Qualifier.APPROX
    return Qualifier.AT_MOST


def _range(match: re.Match[str], first: _Atom, text: str) -> Quantity | None:
    """The range `match` describes, or `None` if it is not one (the first figure stands alone)."""
    second = _read_atom(match, "2")
    if second is None or match.group("plus1") or match.group("plus2"):
        return None
    sep = match.group("sep").strip().lower()
    if sep == "and" and not match.group("between"):
        return None
    if sep == "to" and _FROM.search(text[: match.start()]):
        return None  # "from 5% to 7%" is a change, not a range
    qualifier = _qualifier(match)
    if qualifier in (Qualifier.AT_LEAST, Qualifier.AT_MOST):
        return None
    if first.unit and second.unit and first.unit != second.unit:
        return None
    if first.scale is None and second.scale is not None:
        # "8-10 million": the one scale written applies to both ends.
        first = _Atom(first.value * second.scale, first.step * second.scale, None, first.unit)
    elif first.scale is not None and second.scale is None:
        return None
    if first.value > second.value:
        return None
    return Quantity(
        first.value,
        second.value,
        first.step,
        second.step,
        first.unit or second.unit,
        qualifier,
        is_range=True,
    )


def _build(match: re.Match[str], text: str) -> tuple[Quantity | None, int]:
    """The figure for one regex match and where it ends.

    A rejected range ends after its first figure, so the second is still found.
    """
    first = _read_atom(match, "1")
    if first is None:
        return None, match.end("a1")
    if match.group("sep") is not None:
        ranged = _range(match, first, text)
        if ranged is not None:
            return ranged, match.end()
    qualifier = _qualifier(match)
    inclusive = bool(match.group("qual") and _INCLUSIVE_RE.fullmatch(match.group("qual")))
    if qualifier is Qualifier.EXACT and match.group("plus1"):
        qualifier, inclusive = Qualifier.AT_LEAST, True
    single = Quantity(
        first.value, first.value, first.step, first.step, first.unit, qualifier, inclusive=inclusive
    )
    return single, match.end("a1")


def parse_quantity(text: str) -> Quantity | None:
    """The one figure `text` consists of (surrounding spaces ignored), or `None`.

    >>> parse_quantity("US$1.2 billion").value
    1200000000.0
    """
    stripped = text.strip()
    match = _PATTERN.fullmatch(stripped)
    if match is None:
        return None
    quantity, end = _build(match, stripped)
    return quantity if end == len(stripped) else None


def find_quantities(text: str) -> list[Quantity]:
    """Every figure in `text`, in order of appearance."""
    return [quantity for _, quantity in _scan(text)]


def figure_spans(text: str) -> Iterator[tuple[int, int]]:
    """Bounds of whole figures for quote match-back, excluding trailing count nouns."""
    for match, quantity in _scan(text):
        atom = 2 if quantity.is_range else 1
        end = match.end(f"a{atom}")
        if (
            match.group(f"post{atom}")
            and quantity.unit not in _FIGURE_UNITS
            and not match.group(f"plus{atom}")
        ):
            end = match.start(f"post{atom}")
        yield match.start(), end


def word_figure_spans(text: str) -> Iterator[tuple[int, int]]:
    """Whole figure phrases that use number words, in whitespace-normalised text."""
    start = end = 0
    for match in _NUMBER_WORD.finditer(text):
        joins = bool(end) and text[end : match.start()].casefold() in _WORD_FIGURE_JOINERS
        # A scale attached to digits is already part of a parsed figure ("7 billion").
        if (
            not joins
            and _SCALE_WORD.fullmatch(match.group())
            and _SCALE_BEFORE.search(text[: match.start()])
        ):
            continue
        if not joins:
            if end:
                yield start, end
            start = match.start()
        end = match.end()
    if end:
        yield start, end


def _scan(text: str) -> Iterator[tuple[re.Match[str], Quantity]]:
    position = 0
    while (match := _PATTERN.search(text, position)) is not None:
        quantity, end = _build(match, text)
        if quantity is not None:
            yield match, quantity
        position = max(end, match.start() + 1)


# ---- equality -------------------------------------------------------------------------------


def _rounded(value: Fraction, step: Fraction) -> int:
    """`value` in units of `step`, rounded half away from zero."""
    count = floor(abs(value) / step + _HALF)
    return -count if value < 0 else count


def _same(x: Fraction, x_step: Fraction, y: Fraction, y_step: Fraction) -> bool:
    step = max(x_step, y_step)
    return _rounded(x, step) == _rounded(y, step)


def _kind(quantity: Quantity) -> str:
    if quantity.is_range:
        return "range"
    if quantity.qualifier is Qualifier.AT_LEAST:
        return "min"
    if quantity.qualifier is Qualifier.AT_MOST:
        return "max"
    return "point"


def _extent(
    quantity: Quantity,
) -> tuple[tuple[Fraction, bool] | None, tuple[Fraction, bool] | None]:
    """The values the statement allows, as (limit, includes the limit) for each end.

    Figures and range ends are widened by the rounding of their written digits (a rounded
    figure includes its lower edge and excludes its upper edge); the limit of "over 5 million"
    is the stated value itself, not a measurement rounded to it, and "at least 5 million"
    includes it.
    """
    kind = _kind(quantity)
    if kind == "min":
        return (quantity.low, quantity.inclusive), None
    if kind == "max":
        return None, (quantity.high, quantity.inclusive)
    low = quantity.low - quantity.low_step * _HALF
    high = quantity.high + quantity.high_step * _HALF
    return (low, True), (high, False)


def _below(high: tuple[Fraction, bool] | None, low: tuple[Fraction, bool] | None) -> bool:
    """Whether everything up to `high` lies below everything from `low` on."""
    if high is None or low is None:
        return False
    if high[0] != low[0]:
        return high[0] < low[0]
    return not (high[1] and low[1])  # a shared limit is shared only if both include it


def _apart(a: Quantity, b: Quantity) -> bool:
    a_low, a_high = _extent(a)
    b_low, b_high = _extent(b)
    return _below(a_high, b_low) or _below(b_high, a_low)


def compare(a: Quantity, b: Quantity) -> Comparison:
    """Whether two figures state the same value (see the module docstring). Symmetric."""
    if a.unit != b.unit:
        return Comparison.UNKNOWN
    kind = _kind(a)
    if kind == _kind(b):
        if kind in ("min", "max"):
            # A bound's limit is exact, so only the very same limit agrees.
            if a.low == b.low and a.inclusive == b.inclusive:
                return Comparison.AGREE
        elif _same(a.low, a.low_step, b.low, b.low_step) and _same(
            a.high, a.high_step, b.high, b.high_step
        ):
            return Comparison.AGREE
        elif kind in ("point", "range"):
            return Comparison.DIFFER
    return Comparison.DIFFER if _apart(a, b) else Comparison.UNKNOWN


def quantities_equal(a: Quantity, b: Quantity) -> bool:
    """`True` only for `Comparison.AGREE`: the only answer that may confirm a fact."""
    return compare(a, b) is Comparison.AGREE
