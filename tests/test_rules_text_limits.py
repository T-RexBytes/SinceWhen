"""Text limits (TRD §7.9, FR-CNT-01, FR-CNT-04, T-M1-16).

Every number comes from `config/limits.yaml`: the tests build their text from the loaded limits,
and one test changes the limits to show that the rules follow the config.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pipeline.config import CONFIG_DIR, LimitsConfig, load_file
from pipeline.rules.text_limits import (
    check_brief,
    check_bullets,
    check_source_reason,
    count_words,
    has_ambiguous_boundary,
    split_paragraph_sentences,
    split_sentences,
)

LIMITS = load_file(CONFIG_DIR / "limits.yaml", LimitsConfig)
BULLET = "Nepal raised the flood death toll on Sunday."


def words(count: int) -> str:
    return " ".join(["word"] * count)


# ---- Sentences --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", []),
        ("   ", []),
        ("One sentence only.", ["One sentence only."]),
        ("No final stop", ["No final stop"]),
        ("First one. Second one.", ["First one.", "Second one."]),
        ("Is it so? Yes! Then go.", ["Is it so?", "Yes!", "Then go."]),
        ("It rose 1.2 percent. Then it fell.", ["It rose 1.2 percent.", "Then it fell."]),
        ("Dr. Rao said so. Mr. Smith agreed.", ["Dr. Rao said so.", "Mr. Smith agreed."]),
        ("Talks with the U.S. Treasury began.", ["Talks with the U.S. Treasury began."]),
        ("J. K. Rowling spoke. She left.", ["J. K. Rowling spoke.", "She left."]),
        ("Acme Inc. rose. It fell.", ["Acme Inc. rose.", "It fell."]),
        ("He said it. then left.", ["He said it. then left."]),
        ('She said "go." Then he went.', ['She said "go."', "Then he went."]),
        ("It was 5 p.m. We left.", ["It was 5 p.m. We left."]),
        ("Line one.\n\n  Line   two.", ["Line one.", "Line two."]),
        ("Cost fell. 3 people left.", ["Cost fell.", "3 people left."]),
        (".. Yes. No.", ["..", "Yes.", "No."]),
    ],
)
def test_split_sentences(text: str, expected: list[str]) -> None:
    assert split_sentences(text) == expected


@given(st.text(alphabet="ab .!?1,\n\"'", max_size=60))
def test_split_loses_nothing(text: str) -> None:
    """The sentences, put back together, are the text with its whitespace collapsed."""
    assert " ".join(split_sentences(text)) == " ".join(text.split())


def test_count_words() -> None:
    assert count_words("open-weight coding  model") == 3
    assert count_words("") == 0


# ---- Bullets (FR-CNT-01, FR-CNT-04) ---------------------------------------------------------


def three(bullet: str = BULLET) -> list[str]:
    return [bullet] * LIMITS.bullets.count


def test_good_bullets_pass() -> None:
    assert check_bullets(three(), LIMITS) == ()


@pytest.mark.parametrize("count", [0, 1, 2, 4])
def test_wrong_bullet_count_fails(count: int) -> None:
    assert "bullets.count" in check_bullets([BULLET] * count, LIMITS)


def test_bullet_over_the_character_limit_fails() -> None:
    limit = LIMITS.bullets.max_chars
    at_limit = "A" + "b" * (limit - 2) + "."
    over = "A" + "b" * (limit - 1) + "."
    assert len(at_limit) == limit
    assert check_bullets(three(at_limit), LIMITS) == ()
    assert check_bullets([at_limit, over, at_limit], LIMITS) == ("bullets[1].chars",)


AMBIGUOUS = [
    "The firm moved to the U.S. The board approved the move.",
    "Sales rose in the U.K. Analysts cheered.",
    "Shares of Acme Inc. Beta also rose.",
    "It was 5 p.m. We left.",
    "Orders fell in Dec. Prices held.",
]
CLEAR = [
    "Dr. Rao said so.",
    "Mr. Smith agreed with Prof. Jones.",
    "J. K. Rowling spoke.",
    "It happened on Jan. 5 in Nepal.",
    "Acme Inc. rose in Nepal.",
    "The firm moved to the U.S. last year.",
    "Nepal raised the flood death toll on Sunday.",
]


@pytest.mark.parametrize("text", AMBIGUOUS)
def test_a_capital_after_an_abbreviation_may_start_a_new_sentence(text: str) -> None:
    # The splitter keeps it whole, but cannot tell: such a bullet is rejected, never accepted.
    assert has_ambiguous_boundary(text)
    assert len(split_sentences(text)) == 1
    assert check_bullets([BULLET, text, BULLET], LIMITS) == ("bullets[1].sentences",)


@pytest.mark.parametrize("text", CLEAR)
def test_a_title_a_month_or_a_lower_case_word_is_no_ambiguity(text: str) -> None:
    assert not has_ambiguous_boundary(text)
    assert check_bullets([BULLET, text, BULLET], LIMITS) == ()


def test_two_sentence_bullet_fails() -> None:
    assert check_bullets([BULLET, "It rose. It fell.", BULLET], LIMITS) == ("bullets[1].sentences",)


def test_empty_bullet_fails() -> None:
    assert check_bullets([BULLET, "  ", BULLET], LIMITS) == ("bullets[1].empty",)


def test_bullet_limits_follow_the_config() -> None:
    strict = LIMITS.model_copy(
        update={"bullets": LIMITS.bullets.model_copy(update={"max_chars": 10, "max_sentences": 1})}
    )
    assert check_bullets(three(), LIMITS) == ()
    assert check_bullets(three(), strict) == (
        "bullets[0].chars",
        "bullets[1].chars",
        "bullets[2].chars",
    )


# ---- Brief (TRD §4.5) -------------------------------------------------------------------------


def test_full_brief_limits() -> None:
    what, why = LIMITS.brief.what, LIMITS.brief.why
    assert check_brief(words(what.min), words(why.min), LIMITS) == ()
    assert check_brief(words(what.max), words(why.max), LIMITS) == ()
    assert check_brief(words(what.min - 1), words(why.min), LIMITS) == ("what.words",)
    assert check_brief(words(what.max + 1), words(why.min), LIMITS) == ("what.words",)
    assert check_brief(words(what.min), words(why.min - 1), LIMITS) == ("why.words",)
    assert check_brief(words(what.min), words(why.max + 1), LIMITS) == ("why.words",)


def test_full_brief_needs_a_why() -> None:
    assert check_brief(words(LIMITS.brief.what.min), None, LIMITS) == ("why.present",)


def test_short_brief_limits() -> None:
    what = LIMITS.short_brief.what
    assert check_brief(words(what.min), None, LIMITS, short=True) == ()
    assert check_brief(words(what.max), None, LIMITS, short=True) == ()
    assert check_brief(words(what.min - 1), None, LIMITS, short=True) == ("what.words",)
    assert check_brief(words(what.max + 1), None, LIMITS, short=True) == ("what.words",)
    assert check_brief(words(what.min), "a why", LIMITS, short=True) == ("why.absent",)


# ---- Source lines (FR-SRC-08) ---------------------------------------------------------------


def test_source_reason_limit() -> None:
    limit = LIMITS.source_reason_max_chars
    assert check_source_reason("x" * limit, LIMITS) == ()
    assert check_source_reason("x" * (limit + 1), LIMITS) == ("source_reason.chars",)
    assert check_source_reason("  ", LIMITS) == ("source_reason.chars",)


# ---- Paragraphs ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", []),
        (
            "First paragraph ends here.\nSecond one starts here.",
            ["First paragraph ends here.", "Second one starts here."],
        ),
        (
            "Why the warning comes now\nThe warning comes amid threats.",
            ["The warning comes amid threats."],
        ),
        ("By Jane Roe\nSenior Editor", []),
        ("A caption without a stop\n\n\nBody text follows here.", ["Body text follows here."]),
        ("It is done. Then it was cut", ["It is done."]),
        ("It moved to the U.S.\nThe board agreed.", ["It moved to the U.S.", "The board agreed."]),
        ('She said "go."\nHe went.', ['She said "go."', "He went."]),
    ],
)
def test_split_paragraph_sentences(text: str, expected: list[str]) -> None:
    assert split_paragraph_sentences(text) == expected
