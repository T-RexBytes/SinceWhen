"""Number parsing, normalisation and equality (TRD §7.4, T-M1-11): examples and properties."""

from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from pipeline.rules.numbers import (
    Comparison,
    Qualifier,
    Quantity,
    compare,
    find_quantities,
    parse_quantity,
    quantities_equal,
)

AGREE, DIFFER, UNKNOWN = Comparison.AGREE, Comparison.DIFFER, Comparison.UNKNOWN

# The autouse no-network fixture is function-scoped but stateless, so reusing it is harmless.
PROPERTY = settings(max_examples=200, suppress_health_check=[HealthCheck.function_scoped_fixture])


def q(text: str) -> Quantity:
    parsed = parse_quantity(text)
    assert parsed is not None, text
    return parsed


def value_unit(text: str) -> tuple[float | None, str | None]:
    parsed = q(text)
    return parsed.value, parsed.unit


# ---- parsing --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("1200", 1200.0, None),
        ("1,200", 1200.0, None),
        ("1.2", 1.2, None),
        ("1,203,000,000", 1.203e9, None),
        ("1.2 billion", 1.2e9, None),
        ("1.2bn", 1.2e9, None),
        ("1.2 BN", 1.2e9, None),
        ("3 trillion", 3e12, None),
        ("2tn", 2e12, None),
        ("5k", 5000.0, None),
        ("4 thousand", 4000.0, None),
        ("5m", 5e6, None),
        ("5 mn", 5e6, None),
        ("2B", 2e9, None),
        ("$5", 5.0, "USD"),
        ("US$1.2 billion", 1.2e9, "USD"),
        ("$1.2bn", 1.2e9, "USD"),
        ("USD 40 million", 4e7, "USD"),
        ("40 million dollars", 4e7, "USD"),
        ("€3.5m", 3.5e6, "EUR"),
        ("£250,000", 250000.0, "GBP"),
        ("A$10", 10.0, "AUD"),
        ("₹500", 500.0, "INR"),
        ("₹5,00,000", 500000.0, "INR"),
        ("Rs 500 cr", 5e9, "INR"),
        ("Rs. 2 lakh", 2e5, "INR"),
        ("₹1 lakh crore", 1e12, "INR"),
        ("5 crore rupees", 5e7, "INR"),
        ("12,00,000", 1200000.0, None),
        ("1,00,00,000", 1e7, None),
        ("7 lakh", 7e5, None),
        ("12.5%", 12.5, "%"),
        ("12.5 percent", 12.5, "%"),
        ("12.5 per cent", 12.5, "%"),
        ("2 percentage points", 2.0, "pp"),
        ("50 bps", 50.0, "bps"),
        ("-5%", -5.0, "%"),
        ("\N{MINUS SIGN}5%", -5.0, "%"),
        ("7 billion parameters", 7e9, "parameters"),
        ("30 kg", 30.0, "kg"),
        ("30kg", 30.0, "kg"),
        ("  42  ", 42.0, None),
    ],
)
def test_parses_to_a_value_and_unit(text: str, value: float, unit: str | None) -> None:
    assert value_unit(text) == (value, unit)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "abc",
        "1,5",  # a comma that is neither a Western nor an Indian group
        "1,2,3",
        "1,2345",
        "12,34",
        "3D",
        "Q3",
        "5mph",
        "1.2.3",
        "two million",
        "$",
        "5 and 6",
        "$5 EUR",  # two different currencies
        "5 dollars euros",
        "1" * 31,
    ],
)
def test_text_that_is_not_one_clear_figure_is_not_parsed(text: str) -> None:
    assert parse_quantity(text) is None


def test_the_written_precision_is_kept() -> None:
    assert q("1.2 billion").low_step == Fraction(10**8)
    assert q("1,203,000,000").low_step == 1
    assert q("0.25").low_step == Fraction(1, 100)
    assert q("1.5 lakh").low_step == Fraction(10**4)
    assert q("$3 crore").low_step == Fraction(10**7)


def test_a_figure_is_exact_not_a_float() -> None:
    assert q("0.1").low == Fraction(1, 10)
    assert q("1.2 billion").low == Fraction(12 * 10**8)


@pytest.mark.parametrize(
    ("text", "qualifier"),
    [
        ("about 5 million", Qualifier.APPROX),
        ("nearly 5 million", Qualifier.APPROX),
        ("~5%", Qualifier.APPROX),
        ("over 5 million", Qualifier.AT_LEAST),
        ("more than $5bn", Qualifier.AT_LEAST),
        ("at least 40%", Qualifier.AT_LEAST),
        ("5,000+", Qualifier.AT_LEAST),
        ("under 5 million", Qualifier.AT_MOST),
        ("up to 10 percent", Qualifier.AT_MOST),
        ("fewer than 300", Qualifier.AT_MOST),
        ("no more than 300", Qualifier.AT_MOST),
        ("5 million", Qualifier.EXACT),
    ],
)
def test_qualifiers(text: str, qualifier: Qualifier) -> None:
    assert q(text).qualifier is qualifier


def test_a_range_has_two_ends_and_no_single_value() -> None:
    rng = q("8\N{EN DASH}10 percent")
    assert (rng.low, rng.high, rng.unit, rng.is_range, rng.value) == (
        Fraction(8),
        Fraction(10),
        "%",
        True,
        None,
    )


@pytest.mark.parametrize(
    ("text", "low", "high", "unit"),
    [
        ("8-10", 8, 10, None),
        ("8 - 10", 8, 10, None),
        ("8 to 10", 8, 10, None),
        ("between 8 and 10", 8, 10, None),
        ("8\N{EM DASH}10", 8, 10, None),
        ("$8-10 million", 8 * 10**6, 10**7, "USD"),
        ("$8-$10 million", 8 * 10**6, 10**7, "USD"),
        ("8 million to 10 million", 8 * 10**6, 10**7, None),
        ("1 million-1.5 billion", 10**6, 15 * 10**8, None),
        ("5% to 7%", 5, 7, "%"),
        ("about 8-10", 8, 10, None),
    ],
)
def test_ranges(text: str, low: int, high: int, unit: str | None) -> None:
    rng = q(text)
    assert (rng.low, rng.high, rng.unit, rng.is_range) == (
        Fraction(low),
        Fraction(high),
        unit,
        True,
    )


@pytest.mark.parametrize(
    "text",
    [
        "10-8",  # not ascending: a score or a year span
        "5 and 10",  # "and" is a range only after "between"
        "1 million to 5",  # scale on one end only
        "5% to 7 dollars",  # two units
        "over 8-10",  # a bound on a range cannot be expressed
        "8-10+",
    ],
)
def test_text_that_looks_like_a_range_but_is_not(text: str) -> None:
    assert parse_quantity(text) is None


def test_a_change_from_one_figure_to_another_is_two_figures() -> None:
    found = find_quantities("Inflation went from 5% to 7% in a year")
    assert [(f.low, f.unit, f.is_range) for f in found] == [
        (Fraction(5), "%", False),
        (Fraction(7), "%", False),
    ]


def test_finds_every_figure_in_free_text() -> None:
    text = "Revenue rose 5% to $1.2 billion in Q3 2026 (about 1,200 jobs); stock is up 3D."
    found = find_quantities(text)
    assert [(f.value, f.unit) for f in found] == [
        (5.0, "%"),
        (1.2e9, "USD"),
        (2026.0, None),
        (1200.0, "jobs"),
    ]
    assert found[3].qualifier is Qualifier.APPROX


def test_figures_inside_words_and_identifiers_are_ignored() -> None:
    assert find_quantities("FY2026 results for B2B and GPT-4o on 3D printers, Q4") == []


def test_ambiguous_groupings_are_skipped_and_scanning_goes_on() -> None:
    assert [f.value for f in find_quantities("scores 1,2,3 then 40")] == [40.0]


def test_a_rejected_range_does_not_swallow_its_second_figure() -> None:
    assert [f.value for f in find_quantities("10 to 8 and 6")] == [10.0, 8.0, 6.0]


def test_a_hyphen_glued_between_digits_is_never_a_minus_sign() -> None:
    assert [f.value for f in find_quantities("a 10-8 score")] == [10.0]


def test_a_number_ending_a_sentence_is_found() -> None:
    assert [f.value for f in find_quantities("It cost $5.50. Then 2026.")] == [5.5, 2026.0]


# ---- equality: the examples of TRD §7.4 -----------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("1.2 billion", "1,203,000,000"),  # TRD §7.4
        ("1.2 billion", "1.2 billion"),
        ("1.2 billion", "1.20 billion"),
        ("1.2 billion", "1,200 million"),
        ("1.2 billion", "1200 mn"),
        ("$1.2 billion", "US$1.2bn"),
        ("5 thousand", "0.005 million"),
        ("1.5 lakh", "150,000"),
        ("1.5 lakh", "1,50,000"),
        ("₹1 crore", "₹10,000,000"),
        ("₹1 lakh crore", "₹1,00,000 crore"),
        ("12.5%", "12.5 percent"),
        ("-5%", "\N{MINUS SIGN}5 per cent"),
        ("about 1.2 billion", "1.2 billion"),
        ("8-10%", "8 to 10 percent"),
        ("over 5 million", "more than 5 million"),
        ("up to 300", "at most 300"),
        ("at least 5 million", "≥ 5 million"),
        ("5,000+", "at least 5,000"),
    ],
)
def test_the_same_figure_in_two_formats_agrees(a: str, b: str) -> None:
    assert compare(q(a), q(b)) is AGREE
    assert compare(q(b), q(a)) is AGREE
    assert quantities_equal(q(a), q(b))


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("1.2 billion", "1.3 billion"),  # TRD §7.4
        ("1.2 billion", "1,310,000,000"),
        ("1,203,000,000", "1,203,000,001"),  # written to the unit: no slack
        ("1.25 billion", "1.2 billion"),  # rounds to 1.3 at the coarser precision
        ("12.5%", "12.4%"),
        ("5%", "-5%"),
        ("40 million", "4 million"),
        ("₹5 lakh", "₹50,000"),
        ("8-10%", "8 to 12 percent"),
        ("8-10%", "9-11%"),
        ("8-10%", "11%"),
        ("over 1 million", "800,000"),
        ("under 5%", "7%"),
        ("over 10 million", "under 5 million"),
        ("over 5 million", "under 5 million"),
        ("over 5 million", "at most 5 million"),  # nothing is above and at most 5 million
        ("at least 5 million", "under 5 million"),
        ("at least 5.5 million", "at most 5 million"),
    ],
)
def test_different_figures_differ(a: str, b: str) -> None:
    assert compare(q(a), q(b)) is DIFFER
    assert compare(q(b), q(a)) is DIFFER
    assert not quantities_equal(q(a), q(b))


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("$5 million", "5 million"),  # one has no unit
        ("$5 million", "₹5 million"),  # no conversion between currencies
        ("5%", "5 percentage points"),
        ("5%", "5 bps"),
        ("7 billion parameters", "7 billion tokens"),
        ("8-10%", "9%"),  # a figure inside a range: no contradiction, no confirmation
        ("over 5 million", "6 million"),
        ("over 5 million", "over 8 million"),
        ("over 5 million", "over 5.4 million"),  # a limit is exact: no rounding slack
        ("as many as 5 million", "as many as 5.3 million"),
        ("under 5 million", "under 5.1 million"),
        ("at least 5 million", "at most 5 million"),  # they share the endpoint 5 million
        ("over 5 million", "at least 5 million"),  # same limit, one includes it
        ("under 5 million", "at most 5 million"),
        ("over 5 million", "5 million"),
        ("under 5 million", "5 million"),
    ],
)
def test_figures_that_cannot_confirm_each_other_are_unknown(a: str, b: str) -> None:
    assert compare(q(a), q(b)) is UNKNOWN
    assert compare(q(b), q(a)) is UNKNOWN
    assert not quantities_equal(q(a), q(b))


def test_two_sources_one_figure_each_is_the_figures_differ_case() -> None:
    """FR-BAR-05: the numbers a verifier would find in two sources."""
    source_a = find_quantities("The company reported revenue of $1.2 billion.")
    source_b = find_quantities("Revenue came in at $1.3 billion, it said.")
    assert compare(source_a[0], source_b[0]) is DIFFER


# ---- properties -----------------------------------------------------------------------------

SCALES: dict[str, int] = {
    "thousand": 10**3,
    "k": 10**3,
    "million": 10**6,
    "mn": 10**6,
    "m": 10**6,
    "billion": 10**9,
    "bn": 10**9,
    "b": 10**9,
    "trillion": 10**12,
    "tn": 10**12,
    "lakh": 10**5,
    "crore": 10**7,
    "cr": 10**7,
    "lakh crore": 10**12,
}
PREFIX_UNITS = {"$": "USD", "US$": "USD", "₹": "INR", "€": "EUR", "£": "GBP"}
SUFFIX_UNITS = {
    "%": "%",
    " percent": "%",
    " per cent": "%",
    " percentage points": "pp",
    " bps": "bps",
    " parameters": "parameters",
    " tokens": "tokens",
    " dollars": "USD",
}

mantissas = st.integers(min_value=0, max_value=10**9)
decimals = st.integers(min_value=0, max_value=4)
scale_words = st.sampled_from(sorted(SCALES))


def western(n: int) -> str:
    return f"{n:,}"


def indian(n: int) -> str:
    digits = str(n)
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join([*groups, tail])


def written(mantissa: int, places: int) -> str:
    """`mantissa / 10**places` written with exactly `places` decimals."""
    return f"{Decimal(mantissa).scaleb(-places):f}"


@st.composite
def figure_texts(draw: st.DrawFn) -> str:
    """Any clean figure: prefix, number, scale, unit, qualifier."""
    text = written(draw(mantissas), draw(decimals))
    if draw(st.booleans()):
        sep = draw(st.sampled_from(["", " "]))
        word = draw(scale_words)
        if len(word) == 1 and sep:
            sep = ""  # single letters are scales only when glued
        text += sep + word
    suffix = draw(st.sampled_from(["", *SUFFIX_UNITS]))
    if suffix:
        text += suffix
    else:
        prefix = draw(st.sampled_from(["", *PREFIX_UNITS]))
        text = prefix + text
    qualifier = draw(st.sampled_from(["", "about ", "over ", "under ", "~"]))
    return qualifier + text


@PROPERTY
@given(st.integers(min_value=0, max_value=10**15))
def test_property_western_and_indian_grouping_round_trip(n: int) -> None:
    for text in (str(n), western(n), indian(n)):
        assert q(text).low == n
    assert compare(q(western(n)), q(indian(n))) is AGREE


@PROPERTY
@given(mantissas, decimals, scale_words)
def test_property_scaled_figures_round_trip_exactly(mantissa: int, places: int, word: str) -> None:
    sep = "" if len(word) == 1 else " "
    parsed = q(written(mantissa, places) + sep + word)
    assert parsed.low == Fraction(mantissa, 10**places) * SCALES[word]
    assert parsed.low_step == Fraction(1, 10**places) * SCALES[word]
    assert parsed.unit is None


@PROPERTY
@given(
    mantissas,
    decimals,
    st.sampled_from(sorted(PREFIX_UNITS)),
    st.sampled_from([*sorted(SCALES), ""]),
)
def test_property_currency_prefix_sets_the_unit_and_not_the_value(
    mantissa: int, places: int, prefix: str, word: str
) -> None:
    sep = "" if len(word) == 1 else " "
    body = written(mantissa, places) + (sep + word if word else "")
    assert q(prefix + body).unit == PREFIX_UNITS[prefix]
    assert q(prefix + body).low == q(body).low
    assert compare(q(prefix + body), q(body)) is UNKNOWN  # unit versus no unit


@PROPERTY
@given(mantissas, decimals, st.sampled_from(sorted(SUFFIX_UNITS)))
def test_property_a_unit_word_sets_the_unit_and_not_the_value(
    mantissa: int, places: int, suffix: str
) -> None:
    body = written(mantissa, places)
    assert value_unit(body + suffix) == (float(Decimal(body)), SUFFIX_UNITS[suffix])


@PROPERTY
@given(
    st.integers(min_value=0, max_value=10**6), st.integers(min_value=0, max_value=3), scale_words
)
def test_property_a_scaled_figure_agrees_with_it_written_out(
    mantissa: int, places: int, word: str
) -> None:
    """`1.2 billion` and `1,200,000,000` (Western or Indian grouping) are the same figure."""
    sep = "" if len(word) == 1 else " "
    scaled = q(written(mantissa, places) + sep + word)
    whole = scaled.low
    assert whole.denominator == 1  # scales here are at least 10**3 and places at most 3
    assert compare(scaled, q(western(int(whole)))) is AGREE
    assert compare(scaled, q(indian(int(whole)))) is AGREE


@PROPERTY
@given(st.integers(min_value=0, max_value=10**9), scale_words, st.sampled_from(sorted(SCALES)))
def test_property_scale_invariance(mantissa: int, left: str, right: str) -> None:
    """The same amount written with two different scales agrees (`5 thousand` = `0.005 million`)."""
    amount = mantissa * SCALES[left]
    sep = "" if len(right) == 1 else " "
    if amount % SCALES[right]:
        return  # not a whole number of the other scale
    other = q(written(amount // SCALES[right], 0) + sep + right)
    sep = "" if len(left) == 1 else " "
    assert compare(q(f"{mantissa}{sep}{left}"), other) is AGREE


@PROPERTY
@given(st.integers(min_value=0, max_value=10**9), st.integers(min_value=0, max_value=3))
def test_property_a_value_agrees_with_its_rounding_to_the_coarser_precision(
    thousandths: int, coarse_places: int
) -> None:
    """The rule of §7.4: round the finer figure to the coarser one's precision."""
    exact = Decimal(thousandths) / 1000  # x billion, written to 3 places
    coarse = exact.quantize(Decimal(1).scaleb(-coarse_places), rounding=ROUND_HALF_UP)
    fine_text = f"{exact:.3f} billion"
    coarse_text = f"{coarse:.{coarse_places}f} billion"
    assert compare(q(fine_text), q(coarse_text)) is AGREE
    assert compare(q(f"{int(exact * 10**9):,}"), q(coarse_text)) is AGREE


@PROPERTY
@given(mantissas, mantissas, decimals, scale_words)
def test_property_at_equal_precision_figures_agree_exactly_when_they_are_equal(
    first: int, second: int, places: int, word: str
) -> None:
    sep = "" if len(word) == 1 else " "
    a = q(written(first, places) + sep + word)
    b = q(written(second, places) + sep + word)
    assert (compare(a, b) is AGREE) == (first == second)
    assert (compare(a, b) is DIFFER) == (first != second)


@PROPERTY
@given(figure_texts(), figure_texts())
def test_property_two_figures_that_agree_are_within_their_coarser_precision(
    a_text: str, b_text: str
) -> None:
    a, b = q(a_text), q(b_text)
    if a.qualifier in (Qualifier.AT_LEAST, Qualifier.AT_MOST):
        return
    if b.qualifier in (Qualifier.AT_LEAST, Qualifier.AT_MOST):
        return
    if compare(a, b) is AGREE:
        assert a.unit == b.unit
        assert abs(a.low - b.low) < max(a.low_step, b.low_step)


@PROPERTY
@given(figure_texts(), figure_texts())
def test_property_comparison_is_symmetric(a_text: str, b_text: str) -> None:
    a, b = q(a_text), q(b_text)
    assert compare(a, b) is compare(b, a)


@PROPERTY
@given(figure_texts())
def test_property_every_figure_agrees_with_itself(text: str) -> None:
    assert compare(q(text), q(text)) is AGREE


@PROPERTY
@given(figure_texts(), figure_texts())
def test_property_different_units_never_agree(a_text: str, b_text: str) -> None:
    a, b = q(a_text), q(b_text)
    if a.unit != b.unit:
        assert compare(a, b) is UNKNOWN


@PROPERTY
@given(figure_texts(), st.sampled_from(["Sales were {} last year.", "{}", "(about {})", "{}, up"]))
def test_property_a_figure_in_a_sentence_is_found(text: str, template: str) -> None:
    expected = q(text)
    found = find_quantities(template.format(text))
    assert expected in found or any(f.low == expected.low for f in found)


@PROPERTY
@given(st.text(max_size=80))
def test_property_arbitrary_text_never_raises(text: str) -> None:
    parse_quantity(text)
    find_quantities(text)


@PROPERTY
@given(st.from_regex(r"[0-9,.\- %$a-z]{0,30}", fullmatch=True))
def test_property_figure_like_text_never_raises(text: str) -> None:
    for found in find_quantities(text):
        assert found.low <= found.high


@PROPERTY
@given(mantissas, mantissas, decimals, st.sampled_from(["over", "at least", "under", "up to"]))
def test_property_same_direction_bounds_agree_only_with_exactly_the_same_limit(
    first: int, second: int, places: int, word: str
) -> None:
    a = q(f"{word} {written(first, places)} million")
    b = q(f"{word} {written(second, places)} million")
    assert (compare(a, b) is AGREE) == (first == second)
    assert compare(a, b) is not DIFFER
