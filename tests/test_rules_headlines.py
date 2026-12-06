"""Headline checks (TRD §7.8, FR-CNT-02, FR-CNT-03, T-M1-16).

One test per check, each rejecting a crafted bad headline, plus the bad headlines of
PROMPTS.md §6.1, outlet-suffix cleaning and the claim and figure helpers. Word lists and limits
are read from `config/`; the evidence is tiny synthetic text.
"""

import pytest

from pipeline.config import CONFIG_DIR, AliasesConfig, BannedWordsConfig, LimitsConfig, load_file
from pipeline.rules.headlines import (
    CHECK_NAMES,
    HeadlineRules,
    attributed,
    check_headline,
    clean_headline,
    figures,
    has_attribution_word,
    number_support,
    states_claim,
    states_fact,
    unconfirmed_numbers,
    unsupported_terms,
)
from pipeline.schemas.story import Fact, FactValue

BANNED = load_file(CONFIG_DIR / "banned_words.yaml", BannedWordsConfig)
ALIASES = load_file(CONFIG_DIR / "aliases.yaml", AliasesConfig)
LIMITS = load_file(CONFIG_DIR / "limits.yaml", LimitsConfig)
RULES = HeadlineRules.from_config(BANNED, LIMITS.headline, ALIASES)

I1, I2 = "a" * 12, "b" * 12

EVIDENCE = [
    "EU fines Apple 1.8 billion euros over music streaming rules. The European Commission "
    "announced the fine on Monday.",
    "Amazon released an open-weight coding model. Amazon says the model beats larger rivals on "
    "coding tests. Tata Motors makes cars. The model ships with GPT-5 style tools in 2026.",
    "The death toll rose to 312 in Nepal, officials said. Two firms are affected.",
]


def fact(
    fact_id: str,
    text: str,
    entities: list[str],
    label: str = "confirmed",
    *,
    value: float | None = None,
    unit: str | None = None,
    claimed_by: str | None = None,
    values: list[FactValue] | None = None,
) -> Fact:
    return Fact(
        id=fact_id,
        text=text,
        entities=entities,
        value=value,
        unit=unit,
        label=label,  # type: ignore[arg-type]
        claimed_by=claimed_by,
        values=values or [],
        source_item_ids=[I1, I2],
    )


FINE = fact("f1", "EU fines Apple 1.8 billion euros", ["EU", "Apple"], value=1.8e9, unit="EUR")
TOLL = fact("f2", "The death toll rose to 312 in Nepal", ["Nepal"], value=312.0)
BEATS = fact(
    "f3",
    "Amazon's model beats larger rivals on coding tests",
    ["Amazon", "rivals"],
    "claim",
    claimed_by="Amazon",
)
FACTS = [FINE, TOLL, BEATS]


def verdict(headline: str, facts: list[Fact] | None = None, rules: HeadlineRules = RULES):  # type: ignore[no-untyped-def]
    return check_headline(headline, EVIDENCE, FACTS if facts is None else facts, rules)


# ---- Good headlines pass all seven ------------------------------------------------------------

GOOD = [
    "EU fines Apple 1.8 billion euros over music streaming rules",
    "Nepal raises flood death toll to 312 as search continues",
    "Amazon releases open-weight coding model for developers",
    "Model beats larger rivals on coding tests, Amazon says",
    "Amazon says its model beats larger rivals on coding tests",
    "Model beats larger rivals on coding tests, according to Amazon",
]


@pytest.mark.parametrize("headline", GOOD)
def test_good_headlines_pass_all_seven(headline: str) -> None:
    result = verdict(headline)
    assert result.passed, result.details
    assert result.failed == ()


def test_check_names_cover_all_seven() -> None:
    assert sorted(CHECK_NAMES) == [1, 2, 3, 4, 5, 6, 7]


# ---- Check 1: 6 to 14 words and at most 90 characters (FR-CNT-03) ------------------------------


def test_check_1_word_count_bounds_come_from_the_config() -> None:
    low, high = LIMITS.headline.words.min, LIMITS.headline.words.max
    for count in range(low - 2, high + 3):
        headline = "Amazon releases " + " ".join(["x"] * (count - 2))
        assert (1 in verdict(headline).failed) == (not low <= count <= high), count


def test_check_1_character_limit_comes_from_the_config() -> None:
    limit = LIMITS.headline.max_chars
    start = "Amazon releases open-weight coding model for "
    at_limit = start + "m" * (limit - len(start))
    assert len(at_limit) == limit
    assert LIMITS.headline.words.min <= len(at_limit.split()) <= LIMITS.headline.words.max
    assert 1 not in verdict(at_limit).failed
    assert 1 in verdict(at_limit + "m").failed


def test_check_1_follows_a_changed_limit() -> None:
    narrow = LIMITS.headline.model_copy(update={"max_chars": 20})
    rules = HeadlineRules.from_config(BANNED, narrow, ALIASES)
    assert 1 in verdict(GOOD[2], rules=rules).failed
    assert 1 not in verdict(GOOD[2]).failed


# ---- Check 2: no question or exclamation mark -------------------------------------------------


@pytest.mark.parametrize(
    "headline",
    [
        "Is this the end of closed AI models for Amazon?",
        "Amazon releases open-weight coding model for developers!",
        "Amazon releases open-weight coding model for developers" + chr(0xFF01),
        "Amazon releases open-weight coding model for developers‽",
    ],
)
def test_check_2_rejects_question_and_exclamation(headline: str) -> None:
    assert 2 in verdict(headline).failed


# ---- Check 3: no loaded or hype words ---------------------------------------------------------


@pytest.mark.parametrize("word", BANNED.words)
def test_check_3_rejects_every_banned_word(word: str) -> None:
    headline = f"Amazon releases {word} coding model for developers"
    assert 3 in verdict(headline).failed


def test_check_3_matches_whole_words_and_ignores_case() -> None:
    assert 3 in verdict("Amazon releases an EPIC coding model for developers").failed
    assert (
        3 in verdict("Amazon releases a coding model that" + chr(0x2019) + "s mind-blowing").failed
    )
    assert 3 not in verdict("Amazon releases epics coding model for developers").failed


# ---- Check 4: every name and number is in the evidence ----------------------------------------


def test_check_4_rejects_a_name_the_evidence_lacks() -> None:
    result = verdict("Amazon buys Globex after coding model release")
    assert 4 in result.failed
    assert "Globex" in result.details[result.failed.index(4)]


def test_check_4_rejects_a_figure_the_evidence_lacks() -> None:
    assert 4 in verdict("Nepal raises flood death toll to 400 as search continues").failed


def test_check_4_rejects_a_code_the_evidence_lacks() -> None:
    assert 4 in verdict("Amazon releases open-weight coding model named GPT-9 today").failed
    assert 4 not in verdict("Amazon releases open-weight model with GPT-5 style tools").failed


def test_check_4_rejects_a_number_word_the_evidence_lacks() -> None:
    assert 4 in verdict("Amazon releases open-weight model for three firms today").failed
    assert 4 not in verdict("Amazon releases open-weight model for two firms today").failed


def test_check_4_accepts_aliases_and_possessives() -> None:
    assert 4 not in verdict("European Union fines Apple over music streaming rules").failed
    assert 4 not in verdict("Amazon's open-weight coding model reaches developers today").failed


def test_check_4_takes_names_the_caller_found() -> None:
    result = check_headline(GOOD[2], EVIDENCE, FACTS, RULES, names=["nepal army"])
    assert result.failed == (4,)
    ok = check_headline(GOOD[2], EVIDENCE, FACTS, RULES, names=["Nepal"])
    assert ok.passed


def test_unsupported_terms_lists_every_missing_item() -> None:
    found = unsupported_terms("Globex pays 9 billion dollars for GPT-9", EVIDENCE, RULES)
    assert "Globex" in found
    assert "GPT-9" in found
    assert any(item.startswith("figure") for item in found)
    assert unsupported_terms("Amazon released a model", EVIDENCE, RULES) == ()


# ---- Check 5: every number matches a confirmed fact -------------------------------------------


def test_check_5_rejects_a_number_without_a_confirmed_fact() -> None:
    assert 5 in verdict("EU fines Apple 1.8 billion euros over music streaming rules", []).failed


def test_check_5_rejects_a_number_only_a_claim_holds() -> None:
    claim = fact("f9", "Nepal's toll rose to 312", ["Nepal"], "claim", value=312.0, claimed_by="X")
    result = verdict("Nepal raises flood death toll to 312 as search continues", [claim])
    assert 5 in result.failed


def test_check_5_rejects_a_number_only_a_figures_differ_fact_holds() -> None:
    values = [FactValue(value=312.0, unit=None, source_item_id=I1)] * 2
    differ = fact("f9", "Nepal's toll rose to 312", ["Nepal"], "figures_differ", values=values)
    result = verdict("Nepal raises flood death toll to 312 as search continues", [differ])
    assert 5 in result.failed


def test_check_5_rejects_number_words_and_unread_digits() -> None:
    assert 5 in verdict("Amazon releases open-weight model for two firms today").failed
    assert 5 in verdict("Amazon releases first open-weight coding model for developers").failed
    assert 5 in verdict("Amazon releases open-weight model for 1,5 firms today").failed


def test_check_5_accepts_a_matching_figure_written_differently() -> None:
    other = fact("f9", "Apple fined 1,800,000,000 euros", ["Apple"], value=1.8e9, unit="EUR")
    result = verdict("EU fines Apple 1.8 billion euros over music streaming rules", [other])
    assert result.passed


def test_check_5_accepts_a_number_through_the_fact_value() -> None:
    sparse = fact("f9", "Toll rose", ["Nepal"], value=312.0)
    assert unconfirmed_numbers("Nepal toll hits 312", [sparse]) == ()
    assert unconfirmed_numbers("Nepal toll hits 313", [sparse]) != ()


DEATH_TOLL = fact("f8", "Nepal flood death toll reached 312", ["Nepal"], value=312.0)


def test_check_5_does_not_borrow_a_number_from_an_unrelated_fact() -> None:
    # 312 is a death toll; it says nothing about homes without power.
    headline = "Nepal flood damage leaves 312 homes without power"
    assert unconfirmed_numbers(headline, [DEATH_TOLL]) == ("figure 312",)
    assert unconfirmed_numbers("Nepal flood death toll climbs to 312", [DEATH_TOLL]) == ()
    assert unconfirmed_numbers("312 killed as floods hit Nepal", [DEATH_TOLL]) != ()  # unsure


def test_check_5_needs_the_same_qualifier() -> None:
    # "more than 312" is not the exact 312 the confirmed fact holds, with or without a value.
    assert unconfirmed_numbers("Nepal flood death toll tops more than 312", [DEATH_TOLL]) != ()
    assert unconfirmed_numbers("Nepal flood death toll tops about 312", [DEATH_TOLL]) == ()
    sparse = fact("f9", "Toll rose", ["Nepal"], value=312.0)
    assert unconfirmed_numbers("Nepal toll hits more than 312", [sparse]) != ()
    assert unconfirmed_numbers("Nepal toll hits at least 312", [sparse]) != ()
    over = fact("f9", "Nepal flood death toll rose over 312", ["Nepal"], value=312.0)
    assert unconfirmed_numbers("Nepal flood death toll hits 312", [over]) != ()
    assert unconfirmed_numbers("Nepal flood death toll hits more than 312", [over]) == ()


def test_check_5_rejects_a_borrowed_number_in_a_full_check() -> None:
    evidence = ["Flood damage leaves 312 homes without power. The death toll reached 312."]
    headline = "Nepal flood damage leaves 312 homes without power"
    result = check_headline(headline, [*evidence, "Nepal"], [DEATH_TOLL], RULES)
    assert 5 in result.failed


def test_check_5_digit_ordinals_are_numbers() -> None:
    wanted = figures("Acme ranks 5th among manufacturers in Europe")
    assert wanted.unread == frozenset({"5th"})
    assert wanted.codes == frozenset()
    assert figures("The 21st, 22nd and 103rd").unread == {"21st", "22nd", "103rd"}
    assert figures("Acme uses GPT-5 and H100").codes == {"gpt-5", "h100"}  # still names
    evidence = ["Acme ranks 5th among manufacturers in Europe, a report from Europe said."]
    result = check_headline("Acme ranks 5th among manufacturers in Europe", evidence, [], RULES)
    assert 5 in result.failed


def test_check_5_codes_need_no_fact() -> None:
    assert verdict("Amazon releases open-weight model with GPT-5 style tools").passed


# ---- Check 6: a claim carries attribution and the claimant ------------------------------------


def test_check_6_rejects_a_claim_written_as_fact() -> None:
    result = verdict("Amazon model beats larger rivals on coding tests today")
    assert result.failed == (6,)


@pytest.mark.parametrize("marker", ["says", "said", "claims"])
def test_check_6_accepts_each_attribution_word(marker: str) -> None:
    headline = f"Model beats larger rivals on coding tests, Amazon {marker}"
    assert verdict(headline).passed


def test_check_6_accepts_according_to() -> None:
    assert verdict("Model beats larger rivals on coding tests, according to Amazon").passed


def test_check_6_needs_the_claimant_named() -> None:
    result = verdict("Amazon model beats larger rivals on coding tests, Apple says")
    assert 6 in result.failed
    far = verdict("Amazon model beats larger rivals on coding tests, says the Apple board")
    assert 6 in far.failed


def test_check_6_needs_an_attribution_word() -> None:
    result = verdict("Amazon model beats larger rivals on coding tests, and Amazon agrees")
    assert 6 in result.failed


def test_check_6_ignores_a_claim_the_headline_does_not_state() -> None:
    assert verdict("Amazon releases open-weight coding model for developers").passed


def test_check_6_a_claim_without_entities_is_stated_by_its_words() -> None:
    bare = fact("f9", "Rescue teams reached remote villages", [], "claim", claimed_by="the army")
    assert states_fact("Rescue teams reached remote villages today", bare, RULES)
    assert not states_fact("Rescue teams reached the capital", bare, RULES)
    result = verdict("Rescue teams reached remote villages in Nepal today", [bare])
    assert 6 in result.failed


PATEL = fact(
    "f10",
    "Mayor Patel says the new bridge opens after months of repairs",
    ["Mayor Patel"],
    "claim",
    claimed_by="Mayor Patel",
)
BRIDGE = ["The new bridge opens after months of repairs, Mayor Patel said."]


def test_check_6_catches_a_claim_that_leaves_out_the_claimant() -> None:
    bare = "New bridge opens after months of repairs"
    assert states_claim(bare, PATEL, RULES)
    assert not states_fact(bare, PATEL, RULES)  # the claimant is not named
    assert 6 in check_headline(bare, BRIDGE, [PATEL], RULES).failed
    said = "New bridge opens after months of repairs, Mayor Patel says"
    assert check_headline(said, BRIDGE, [PATEL], RULES).passed
    other = "Council approves new budget after months of talks"
    assert not states_claim(other, PATEL, RULES)


def test_check_6_the_proposition_is_matched_by_words_and_figures() -> None:
    toll = fact("f11", "The army says it has rescued 4,000 people", [], "claim", claimed_by="army")
    assert states_claim("Rescuers saved 4,000 people from flooded villages", toll, RULES)
    assert states_claim("Army rescued people trapped by floods", toll, RULES)
    assert not states_claim("Rescue teams search flooded villages", toll, RULES)
    assert not states_claim("Rescuers saved 5,000 villagers", toll, RULES)


def test_states_fact_figures_and_entities() -> None:
    assert states_fact("Nepal raises toll to 312", TOLL, RULES)
    assert not states_fact("Nepal raises toll to 313", TOLL, RULES)
    assert not states_fact("India raises toll to 312", TOLL, RULES)


def test_states_fact_needs_unread_numbers_as_written() -> None:
    wordy = fact("f9", "Two million people fled Nepal", ["Nepal"], "claim", claimed_by="UN")
    assert states_fact("Two million flee Nepal", wordy, RULES)
    assert not states_fact("Millions flee Nepal", wordy, RULES)


def test_states_fact_figures_differ() -> None:
    values = [
        FactValue(value=312.0, unit=None, source_item_id=I1),
        FactValue(value=320.0, unit=None, source_item_id=I2),
    ]
    differ = fact("f9", "Nepal's toll rose to 312", ["Nepal"], "figures_differ", values=values)
    assert states_fact("Nepal toll reaches 320", differ, RULES)
    assert states_fact("Nepal toll reaches 312", differ, RULES)
    assert not states_fact("Nepal toll reaches 400", differ, RULES)
    assert not states_fact("India toll reaches 320", differ, RULES)


def test_the_claimant_must_be_the_speaker_of_the_attribution() -> None:
    wrong = "Acme model outperforms rivals, Beta says after Acme launch"
    assert not attributed(wrong, "Acme", RULES)
    assert attributed(wrong, "Beta", RULES)
    assert not attributed("Beta says Acme model outperforms rivals", "Acme", RULES)
    assert not attributed("Acme says Beta model outperforms rivals", "Beta", RULES)
    assert not attributed("Acme launch Beta says model outperforms rivals", "Acme", RULES)
    assert not attributed("Model outperforms rivals, according to Beta on Acme", "Acme", RULES)
    assert not attributed("Model beats rivals, according to officials in Acme", "Acme", RULES)
    evidence = ["Acme says its model outperforms rivals. Beta says the launch was late."]
    claim = fact("f12", "Acme model outperforms rivals", ["Acme"], "claim", claimed_by="Acme")
    assert 6 in check_headline(wrong, evidence, [claim], RULES).failed
    right = "Model outperforms rivals after launch, Acme says"
    assert check_headline(right, evidence, [claim], RULES).passed


def test_attributions_that_name_the_speaker_beside_the_verb() -> None:
    assert attributed("Model beats rivals, Acme spokesperson says", "Acme", RULES)
    assert attributed("Model beats rivals, Mayor Patel says", "Mayor Patel", RULES)
    assert attributed("Model beats rivals, says Acme", "Acme", RULES)
    assert attributed("Model beats rivals, said Mayor Patel", "Mayor Patel", RULES)
    assert attributed("Model beats rivals, according to the army", "army", RULES)
    assert attributed("According to Acme, model beats rivals", "Acme", RULES)
    assert attributed("Acme claims model beats rivals", "Acme", RULES)


def test_attribution_helpers() -> None:
    assert has_attribution_word("Amazon says so")
    assert has_attribution_word("According to Amazon, yes")
    assert not has_attribution_word("Amazon sayings and claimants")
    assert attributed("Amazon says it works", "Amazon", RULES)
    assert attributed("It works, says Amazon", "Amazon", RULES)
    assert attributed("It works, according to Amazon", "Amazon", RULES)
    assert attributed("It works, Amazon's chief says", "Amazon", RULES)
    assert not attributed("Amazon built it, Apple says", "Amazon", RULES)
    assert not attributed("Amazon says it works", "Apple", RULES)
    assert not attributed("Amazon makes it work", "Amazon", RULES)


# ---- Check 7: a concrete subject first ---------------------------------------------------------


@pytest.mark.parametrize("opener", BANNED.vague_openers)
def test_check_7_rejects_every_vague_opener(opener: str) -> None:
    headline = f"{opener} Amazon releases open-weight coding model for developers"
    assert 7 in verdict(headline).failed


@pytest.mark.parametrize("pronoun", ["It", "It's", "They", "He", "She", "These", "Their", "His"])
def test_check_7_rejects_an_unresolved_pronoun_subject(pronoun: str) -> None:
    assert 7 in verdict(f"{pronoun} remains closed after flooding in Nepal").failed
    evidence = ["It remains closed after flooding in Nepal."]
    assert (
        7 in check_headline("It remains closed after flooding in Nepal", evidence, [], RULES).failed
    )


def test_check_7_ignores_case_and_curly_apostrophes() -> None:
    assert (
        7
        in verdict(
            "here" + chr(0x2019) + "s Amazon releasing open-weight coding model for developers"
        ).failed
    )
    assert 7 in verdict('"Why Amazon released open-weight coding model for developers"').failed
    assert 7 not in verdict("Whyalla steelworks reopen after flood damage in Nepal").failed


def test_check_7_rejects_an_empty_headline() -> None:
    assert 7 in verdict("").failed


# ---- PROMPTS.md §6.1 bad headlines --------------------------------------------------------------

BAD_EXAMPLES = [
    ("Amazon" + chr(0x2019) + "s new model changes everything", 1),
    ("Is this the end of closed AI models?", 2),
    ("You won't believe what Amazon just released", 3),
    ("Amazon model beats GPT-class rivals on coding tests", 6),
    ("Here's what you need to know about Amazon's model", 7),
    ("Amazon releases a model", 1),
]


@pytest.mark.parametrize(("headline", "check"), BAD_EXAMPLES)
def test_prompts_bad_headlines_are_caught(headline: str, check: int) -> None:
    evidence = [
        "Amazon released a model. Amazon says the model beats GPT-class rivals on coding tests."
    ]
    claim = fact(
        "f1",
        "Amazon's model beats GPT-class rivals on coding tests",
        ["Amazon"],
        "claim",
        claimed_by="Amazon",
    )
    result = check_headline(headline, evidence, [claim], RULES)
    assert check in result.failed, result.details


def test_every_failed_check_is_reported() -> None:
    result = verdict("Why? Globex slams everyone for 9 billion!")
    assert 1 in verdict("Why? Globex slams!").failed
    assert result.failed == (2, 3, 4, 5, 7)
    assert len(result.details) == len(result.failed)


# ---- Figures ----------------------------------------------------------------------------------


def test_figures_reads_numbers_words_and_codes() -> None:
    found = figures("GPT-5 gets 1.2 billion users in 2026, two firms say, 1,5 and Q3")
    assert [q.value for q in found.quantities] == [1.2e9, 2026.0]
    assert found.unread == {"two", "1,5"}
    assert found.codes == {"gpt-5", "q3"}


# ---- Cleaning outlet suffixes -----------------------------------------------------------------

OUTLETS = ["Reuters", "BBC News", "The Guardian", "Al Jazeera"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Nepal raises toll to 312 - Reuters", "Nepal raises toll to 312"),
        ("Nepal raises toll to 312 | Reuters", "Nepal raises toll to 312"),
        ("Nepal raises toll to 312 " + chr(0x2013) + " Reuters", "Nepal raises toll to 312"),
        ("Nepal raises toll to 312 — reuters", "Nepal raises toll to 312"),
        ("Nepal raises toll to 312 - BBC", "Nepal raises toll to 312"),
        ("Nepal raises toll to 312 - BBC News", "Nepal raises toll to 312"),
        ("Nepal raises toll to 312 | Guardian", "Nepal raises toll to 312"),
        ("Nepal raises toll to 312 - Al Jazeera - Reuters", "Nepal raises toll to 312"),
        ("  Nepal   raises toll\n to 312 - Reuters ", "Nepal raises toll to 312"),
        ("Nepal raises toll to 312", "Nepal raises toll to 312"),
        ("Nepal raises toll - to 312", "Nepal raises toll - to 312"),
        ("Nepal - Reuters says toll is 312", "Nepal - Reuters says toll is 312"),
        ("Reuters-style toll rises", "Reuters-style toll rises"),
        ("- Reuters", "- Reuters"),
        ("| - Reuters", "| - Reuters"),
    ],
)
def test_clean_headline(raw: str, expected: str) -> None:
    cleaned = clean_headline(raw, [*OUTLETS, "Reuters", "BBC", "Guardian"])
    assert cleaned == expected


def test_an_unknown_outlet_is_left_alone() -> None:
    assert clean_headline("Toll rises - Some Daily", OUTLETS) == "Toll rises - Some Daily"


# ---- Check 5 with the AI off: a number two independent outlets both state (owner 2026-12-06) ---


def support(headline: str, **statements: list[str]) -> dict[str, tuple[set[str], set[str]]]:
    found = number_support(headline, statements, RULES)
    return {entry.label: (set(entry.supporters), set(entry.conflicts)) for entry in found}


TOLL_LINE = "Nepal flood death toll climbs to 312"


def test_support_two_outlets_state_the_same_number_for_the_same_thing() -> None:
    got = support(
        TOLL_LINE,
        a=[TOLL_LINE],
        b=["Rescuers search on. The death toll rose to 312 on Sunday."],
    )
    assert got == {"figure 312": ({"a", "b"}, set())}


def test_support_the_same_number_for_a_different_thing_is_no_support() -> None:
    got = support(
        "Nepal floods leave 312 dead",
        a=["Nepal floods leave 312 dead"],
        b=["Floods left 312 homes without power."],
    )
    assert got == {"figure 312": ({"a"}, set())}  # 312 dead is not 312 homes
    toll = support(TOLL_LINE, a=[TOLL_LINE], b=["Floods left 312 homes without power."])
    assert toll == {"figure 312": ({"a"}, set())}


def test_support_a_bound_is_not_the_exact_figure() -> None:
    got = support(
        "Nigeria: 80 killed in Plateau attacks",
        a=["Nigeria: 80 killed in Plateau attacks"],
        b=["At least 80 killed in attacks"],
    )
    assert got == {"figure 80": ({"a"}, {"b"})}


def test_support_a_different_figure_for_the_same_thing_is_a_conflict() -> None:
    got = support(
        "Nigeria: 80 killed in Plateau attacks",
        a=["Nigeria: 80 killed in Plateau attacks"],
        b=["80 killed in attacks"],
        c=["Police say 95 killed in the attacks"],
    )
    assert got == {"figure 80": ({"a", "b"}, {"c"})}


def test_support_a_year_needs_the_same_event_word_and_name() -> None:
    headline = "Schumer to retire in 2028"
    got = support(
        headline,
        a=[headline],
        b=["Chuck Schumer says he will retire in 2028."],
        c=["Schumer leaves office in 2029."],
        d=["Senator Smith will retire in 2028."],
    )
    # c states another event, d another person: neither supports nor conflicts.
    assert got == {"figure 2028": ({"a", "b"}, set())}
    other = support(headline, a=[headline], b=["Schumer will retire in 2029."])
    assert other == {"figure 2028": ({"a"}, {"b"})}


def test_support_number_words_must_match_as_written() -> None:
    headline = "Two killed in Somalia clashes"
    got = support(
        headline, a=[headline], b=["Two killed in clashes."], c=["Three killed in clashes."]
    )
    assert got == {"two": ({"a", "b"}, {"c"})}


def test_support_digit_ordinals_are_numbers_too() -> None:
    got = support("Acme ranks 5th in Europe", a=["Acme ranks 5th in Europe"], b=["Acme ranks 5th."])
    assert got == {"5th": ({"a", "b"}, set())}


def test_support_a_number_with_nothing_to_bind_to_is_unclear() -> None:
    got = support("In 312, Rome fell", a=["In 312, Rome fell"], b=["In 312, Rome fell"])
    assert got["figure 312"][0] == set()
