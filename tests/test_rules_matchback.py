"""Quote match-back (FR-BAR-07, a4-verifier.md Part 2 step 4).

Bar-critical: a quote that is not whole in its source's text must never match, or a fact the AI
invented could be printed.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pipeline.rules.entities import EntityMatcher
from pipeline.rules.matchback import normalise_for_match, quote_in_text, unsupported_names

SOURCE = (
    "Northwind Labs released Lantern on Monday.  The model has 40 billion parameters,\n"
    "the company said. Shares rose 15% to $5.25 and 1,200 staff will move."
)


@pytest.mark.parametrize(
    "quote",
    [
        "Northwind Labs released Lantern on Monday.",
        "The model has 40 billion parameters",
        "the company said",
        "Shares rose 15% to $5.25",
        "1,200 staff",
        "Lantern on Monday. The model",  # whitespace and line breaks collapse
        "parameters, the company said",  # a line break inside the source text
        "Monday",
    ],
)
def test_found_quotes_match(quote: str) -> None:
    assert quote_in_text(quote, [SOURCE])


@pytest.mark.parametrize(
    "quote",
    [
        "Northwind Labs released Lantern on Tuesday.",  # a changed word
        "northwind labs released lantern",  # case is not loosened
        "The model has 50 billion parameters",  # a changed figure
        "Lantern released Northwind Labs",  # word order
        "",
        "   ",
        "40 billion parameters and more",  # a quote longer than the text it came from
    ],
)
def test_invented_quotes_do_not_match(quote: str) -> None:
    assert not quote_in_text(quote, [SOURCE])


@pytest.mark.parametrize(
    ("quote", "text"),
    [
        ("40 billion", "It has 140 billion parameters."),  # figure starts mid-number
        ("5 billion", "It has 0.5 billion parameters."),  # a decimal part
        ("200 staff", "Some 1,200 staff will move."),  # a thousands group
        ("5%", "Shares rose 15%."),
        ("1.2", "Shares rose 1.25 times."),  # figure ends mid-number
        ("1.2", "Shares rose 1.2.5 times."),
        ("3", "Between 3-5 people."),  # a range
        ("10", "On 10/12 it opened."),
        ("9", "At 9:30 it opened."),
        ("Lantern", "The Lanterns shone."),  # a word ending mid-word
        ("antern", "The Lantern shone."),  # a word starting mid-word
        ("model has 4", "The model has 40 billion parameters."),  # ends mid-figure
    ],
)
def test_a_quote_must_not_start_or_end_mid_word_or_mid_figure(quote: str, text: str) -> None:
    assert not quote_in_text(quote, [text])


@pytest.mark.parametrize(
    ("quote", "text"),
    [
        ("$5 million", "It cost A$5 million."),
        ("5", "Shares rose 15% to $5."),
        ("5 million", "It cost EUR 5 million."),
        ("5%", "Shares fell \u22125%."),
        ("$5", "The adjustment was +$5."),
        ("5", "It rose 5%."),
        ("5", "It rose to 5 million."),
        ("5", "It was 5,000+ or more."),
        ("5,000", "It was 5,000+ or more."),
        ("5 million", "It cost 5 million to 7 million."),
        ("7 million", "It cost 5\u20137 million."),
        ("7 million", "It cost between 5 and 7 million."),
        ("two million users joined Lantern", "Twenty-two million users joined Lantern."),
        ("Lantern flew 5", "Lantern flew 5 km"),
        ("Lantern flew 5", "Lantern flew 5 miles"),
        ("Lantern weighs 5", "Lantern weighs 5 kg."),
        ("Lantern draws 5", "Lantern draws 5 MW."),
        ("5 million", "It covers 5 million acres."),
    ],
)
def test_quote_cannot_clip_currency_sign_or_range(quote: str, text: str) -> None:
    assert not quote_in_text(quote, [text])


@pytest.mark.parametrize(
    ("quote", "text"),
    [
        ("40 billion", "It has 40 billion parameters."),
        ("40 billion", "It has (40 billion) parameters."),
        ("$5", "Shares rose 15% to $5."),
        ("Acme", "Acme's CEO spoke."),  # a possessive is not part of the name
        ("40 billion", "Funding of 2025: 40 billion."),
        ("1.2", "It rose by 1.2."),  # the sentence full stop is not a decimal point
        ("7", "It has 7."),
        ("Monday", "On Monday, it opened."),
        ("a", "a"),
    ],
)
def test_whole_words_and_figures_match_despite_punctuation(quote: str, text: str) -> None:
    assert quote_in_text(quote, [text])


def test_later_clean_occurrence_is_found_after_an_unclean_one() -> None:
    assert quote_in_text("40 billion", ["It has 140 billion, not 40 billion."])
    assert not quote_in_text("40 billion", ["It has 140 billion, not 240 billion."])


def test_typographic_quotes_and_apostrophes_are_normalised() -> None:
    text = "The CEO said \u201cwe\u2019re shipping\u201d on Monday."
    assert quote_in_text('said "we\'re shipping" on Monday', [text])
    assert quote_in_text("said \u201cwe're shipping\u201d", [text])


def test_composed_and_decomposed_accents_match() -> None:
    assert quote_in_text("caf\u00e9 opened", ["The cafe\u0301 opened today."])


def test_non_breaking_spaces_collapse() -> None:
    assert quote_in_text("40\u00a0billion parameters", ["It has 40 billion\u202fparameters."])


def test_each_text_is_searched_on_its_own() -> None:
    # The end of the first and the start of the second would form this quote if they were joined.
    assert not quote_in_text("rose sharply", ["Shares rose", "sharply today"])
    assert quote_in_text("sharply today", ["Shares rose", "sharply today"])


def test_no_texts_never_match() -> None:
    assert not quote_in_text("anything", [])


def test_normalise_for_match() -> None:
    assert normalise_for_match("  a\u2019b \u201cc\u201d \n d\t") == 'a\'b "c" d'


@given(st.text(min_size=1, max_size=60))
def test_a_text_matches_itself_only_at_its_edges(text: str) -> None:
    normalised = normalise_for_match(text)
    if normalised:
        # Never raises, and a quote that is the whole text only fails on the edge rules when the
        # text itself starts or ends beside nothing, which cannot reject it.
        assert quote_in_text(text, [text])


@given(st.text(min_size=1, max_size=40), st.text(max_size=40), st.text(max_size=40))
def test_a_quote_found_inside_text_matches_when_surrounded_by_spaces(
    quote: str, before: str, after: str
) -> None:
    wanted = normalise_for_match(quote)
    if wanted and not before.strip() and not after.strip():
        assert quote_in_text(quote, [f"{before} {quote} {after}"])


MATCHER = EntityMatcher({"Amazon Web Services": ["AWS"]}, ["The", "After"])


@pytest.mark.parametrize(
    ("text", "quotes", "missing"),
    [
        ("Northwind Labs released Lantern", ["Northwind Labs released Lantern on Monday."], ()),
        # The name is in a different quote than the others: one quote is enough.
        ("Northwind Labs and Globex met", ["Northwind Labs met.", "Globex spoke."], ()),
        (
            "Northwind Labs released Lantern after buying Globex",
            ["Northwind Labs released Lantern."],
            ("Globex",),
        ),
        ("AWS opened a site", ["Amazon Web Services opened a site."], ()),  # an alias counts
        ("After the launch Northwind Labs spoke", ["Northwind Labs spoke."], ()),  # stop word
        ("Northwind Labs spoke", [], ("Northwind Labs",)),  # no quote, no support
        ("the model has 40 billion parameters", ["it has 40 billion parameters"], ()),  # no names
    ],
)
def test_unsupported_names(text: str, quotes: list[str], missing: tuple[str, ...]) -> None:
    assert unsupported_names(text, quotes, MATCHER, ["The", "After"]) == missing
