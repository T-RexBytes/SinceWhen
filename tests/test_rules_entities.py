"""Entity keys, alias matching and capitalised names (TRD §7.5, T-M1-11)."""

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from pipeline.config import AliasesConfig, load_config
from pipeline.local_models import Entity
from pipeline.local_models.fakes import FakeEntityExtractor
from pipeline.rules.entities import EntityMatcher, capitalised_names, normalise_name

PROPERTY = settings(max_examples=200, suppress_health_check=[HealthCheck.function_scoped_fixture])

ALIASES = {
    "Amazon Web Services": ["AWS"],
    "United States": ["US", "U.S."],
    "Google DeepMind": ["DeepMind", "Google Deep Mind"],
}
STOP_WORDS = ["The", "A", "In", "Says", "March", "New"]
NBSP = chr(0xA0)


@pytest.fixture(scope="module")
def matcher() -> EntityMatcher:
    return EntityMatcher(ALIASES, STOP_WORDS)


# ---- normalisation --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("Apple", "apple"),
        ("APPLE", "apple"),
        ("Apple's", "apple"),
        ("Apple\N{RIGHT SINGLE QUOTATION MARK}s", "apple"),
        ("  Tata   Motors  ", "tata motors"),
        ("Tata-Motors", "tata motors"),
        ("U.S.", "us"),
        ("St. Louis", "st louis"),
        ("O'Brien", "obrien"),
        ("Procter & Gamble", "procter gamble"),
        ("GPT-5", "gpt 5"),
        ("Zoë", "zoë"),
        ("...", ""),
        ("", ""),
    ],
)
def test_normalise_name(name: str, key: str) -> None:
    assert normalise_name(name) == key


def test_combining_marks_stay_with_their_letters() -> None:
    assert normalise_name("नमस्ते") == "नमस्ते"


@PROPERTY
@given(st.text(max_size=60))
def test_property_normalising_is_idempotent(name: str) -> None:
    assert normalise_name(normalise_name(name)) == normalise_name(name)


@PROPERTY
@given(st.text(alphabet=st.characters(codec="ascii"), max_size=40))
def test_property_case_and_possessives_do_not_change_the_key(name: str) -> None:
    assert normalise_name(name.upper()) == normalise_name(name.lower())
    assert normalise_name(name + "'s") == normalise_name(name + "\N{RIGHT SINGLE QUOTATION MARK}s")


# ---- aliases --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("AWS", "amazon web services"),
        ("aws", "amazon web services"),
        ("Amazon Web Services", "amazon web services"),
        ("AMAZON WEB SERVICES'", "amazon web services"),
        ("U.S.", "united states"),
        ("US", "united states"),
        ("DeepMind", "google deepmind"),
        ("Google Deep Mind", "google deepmind"),
        ("Unlisted Co", "unlisted co"),
    ],
)
def test_resolve(matcher: EntityMatcher, name: str, key: str) -> None:
    assert matcher.resolve(name) == key


def test_same_entity(matcher: EntityMatcher) -> None:
    assert matcher.same_entity("AWS", "Amazon Web Services")
    assert matcher.same_entity("Apple's", "APPLE")
    assert not matcher.same_entity("Apple", "Apple Daily")
    assert not matcher.same_entity("...", "...")  # nothing is not the same thing as nothing


@PROPERTY
@given(st.text(max_size=40))
def test_property_resolving_is_idempotent(name: str) -> None:
    matcher = EntityMatcher(ALIASES)
    once = matcher.resolve(name)
    assert matcher.resolve(once) == once


@PROPERTY
@given(st.sampled_from([n for names in ALIASES.values() for n in names] + list(ALIASES)))
def test_property_every_name_resolves_to_its_canonical_key(name: str) -> None:
    canonical = next(c for c, names in ALIASES.items() if name == c or name in names)
    matcher = EntityMatcher(ALIASES)
    assert matcher.resolve(name) == normalise_name(canonical)
    assert matcher.resolve(name.upper()) == normalise_name(canonical)


def test_the_real_alias_map_is_consistent_and_idempotent() -> None:
    config = load_config().aliases
    matcher = EntityMatcher.from_config(config)
    for canonical, variants in config.aliases.items():
        key = matcher.resolve(canonical)
        assert key == normalise_name(canonical)
        assert matcher.resolve(key) == key
        assert all(matcher.resolve(v) == key for v in variants)
    assert matcher.resolve("AWS") == matcher.resolve("Amazon Web Services")


def test_a_name_that_maps_to_two_entities_is_rejected() -> None:
    with pytest.raises(ValueError, match="names both"):
        EntityMatcher({"Amazon": ["AWS"], "Amazon Web Services": ["A.W.S.", "aws"]})


def test_an_alias_without_letters_or_digits_is_rejected() -> None:
    with pytest.raises(ValueError, match="no letters or digits"):
        EntityMatcher({"Amazon": ["..."]})


def test_a_name_listed_for_the_same_entity_twice_is_fine() -> None:
    matcher = EntityMatcher({"Amazon": ["AMZN", "amzn", "Amazon"]})
    assert matcher.resolve("amzn") == "amazon"


def test_from_config_uses_the_config_stop_words() -> None:
    config = AliasesConfig(aliases={"Amazon": ["AMZN"]}, stop_words=["Report"])
    keys = EntityMatcher.from_config(config).key_entities("Report Tesla")
    assert keys == {"tesla"}


# ---- capitalised names ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("Tata Motors expands in Pune", ("Tata Motors", "Pune")),
        ("The Hague court rules", ("Hague",)),
        ("Apple, Google and Meta meet", ("Apple", "Google", "Meta")),
        ("Apple Google", ("Apple Google",)),
        ("Apple\nGoogle", ("Apple", "Google")),
        ("the court in Delhi", ("Delhi",)),
        ("it said GPT-5 is faster than GPT-4", ("GPT-5", "GPT-4")),
        ("OpenAI's model beats OpenAI's rival", ("OpenAI's",)),
        ("Satya Nadella says Microsoft Azure grew", ("Satya Nadella", "Microsoft Azure")),
        ("New York in March", ("York",)),
        ("A J Smith", ("J Smith",)),
        ("lower case only", ()),
        ("", ()),
        ("5G rollout", ()),
        ("Apple" + NBSP + "Inc reports", ("Apple Inc",)),
    ],
)
def test_capitalised_names(text: str, names: tuple[str, ...]) -> None:
    found = capitalised_names(text, STOP_WORDS)
    assert found == names


def test_capitalised_names_without_a_stop_list_keep_every_capitalised_word() -> None:
    assert capitalised_names("The Hague") == ("The Hague",)


@PROPERTY
@given(st.text(max_size=80))
def test_property_capitalised_names_never_raise_and_are_unique(text: str) -> None:
    names = capitalised_names(text, STOP_WORDS)
    assert len(set(names)) == len(names)
    assert all(len(normalise_name(name)) >= 2 for name in names)


# ---- key entities ---------------------------------------------------------------------------


def test_key_entities_join_model_entities_and_capitalised_names(matcher: EntityMatcher) -> None:
    text = "AWS and the U.S. government sign a deal with Infosys in March"
    fake = FakeEntityExtractor({"U.S.": "GPE", "Infosys": "ORG"})
    (extracted,) = fake.extract([text])
    assert matcher.key_entities(text, extracted) == {
        "amazon web services",
        "united states",
        "infosys",
    }


def test_key_entities_without_a_model_use_capitalised_names_only(matcher: EntityMatcher) -> None:
    assert matcher.key_entities("DeepMind unveils a model") == {"google deepmind"}


def test_key_entities_drop_names_that_normalise_to_nothing(matcher: EntityMatcher) -> None:
    assert matcher.key_entities("hello", [Entity("...", "ORG"), Entity("Infosys", "ORG")]) == {
        "infosys"
    }


def test_two_items_about_one_company_share_a_key_under_different_names(
    matcher: EntityMatcher,
) -> None:
    a = matcher.key_entities("AWS outage hits customers")
    b = matcher.key_entities("Amazon Web Services outage hits customers")
    assert a & b == {"amazon web services"}


@PROPERTY
@given(st.lists(st.sampled_from(["Apple", "Tata Motors", "AWS", "Infosys", "U.S."]), unique=True))
def test_property_key_entities_do_not_depend_on_order(names: list[str]) -> None:
    matcher = EntityMatcher(ALIASES, STOP_WORDS)
    forward = matcher.key_entities("", [Entity(n, "ORG") for n in names])
    backward = matcher.key_entities("", [Entity(n, "ORG") for n in reversed(names)])
    assert forward == backward


# ---- mentions -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "name", "expected"),
    [
        ("Infosys said profit rose", "Infosys", True),
        ("INFOSYS said profit rose", "infosys", True),
        ("Infosys's profit rose", "Infosys", True),
        ("Infosysia said profit rose", "Infosys", False),  # whole words only
        ("Tata Motors said profit rose", "Tata", True),
        ("Tata Motors said profit rose", "Motors Tata", False),
        ("Amazon Web Services said", "AWS", True),
        ("AWS said", "Amazon Web Services", True),
        ("Hosted on AWS today", "AWS", True),
        ("Washington and the U.S. agree", "United States", True),
        ("Washington and the US agree", "U.S.", True),
        ("Tell us about it", "United States", False),  # the pronoun is not the country
        ("Tell us about it", "US", False),
        ("Tell US about it", "US", True),
        ("Nothing here", "Infosys", False),
        ("anything", "...", False),
        ("", "Infosys", False),
    ],
)
def test_mentions(matcher: EntityMatcher, text: str, name: str, expected: bool) -> None:
    assert matcher.mentions(text, name) is expected


# An all-capital alias (`US`, `AWS`) matches case-sensitively by design, so `us` in a text is the
# pronoun, not a mention. Names that differ from such an alias only in case are not generated.
ALL_CAPITAL_ALIASES = {
    alias
    for aliases in ALIASES.values()
    for alias in aliases
    if alias == alias.upper() and alias != alias.lower()
}


@pytest.mark.parametrize(
    ("text", "name", "expected"),
    [
        ("before uS after", "uS", False),
        ("before us after", "us", False),
        ("before aws after", "aws", False),
        ("before US after", "US", True),
        ("before AWS after", "AWS", True),
    ],
)
def test_all_capital_alias_needs_exact_case(
    matcher: EntityMatcher, text: str, name: str, expected: bool
) -> None:
    assert matcher.mentions(text, name) is expected


@PROPERTY
@given(
    st.text(alphabet=st.characters(codec="ascii", categories=["L", "N"]), min_size=2, max_size=20)
)
def test_property_a_name_is_mentioned_in_a_text_that_contains_it(name: str) -> None:
    assume(
        not any(
            name.casefold() == alias.casefold() and name != alias for alias in ALL_CAPITAL_ALIASES
        )
    )
    matcher = EntityMatcher(ALIASES, STOP_WORDS)
    assert matcher.mentions(f"before {name} after", name)
    assert matcher.mentions(f"before {name.upper()}, after", name)
