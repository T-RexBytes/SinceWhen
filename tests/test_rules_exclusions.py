"""Exclusion rules (TRD §7.1, FR-SRC-04, T-M1-08).

`fixtures/rules/exclusions.json` holds one case per exclusion in `config/exclusions.yaml`
(each must not be kept) and near misses (each must be kept). A test checks that every
configured pattern, label and phrase has a case, so adding one to the config without a
fixture fails here.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pipeline.config import CONFIG_DIR, ExclusionsConfig, HeadlineExclusions, load_file
from pipeline.rules.exclusions import (
    ExclusionRules,
    Verdict,
    classify,
    final_drop_reason,
    headline_signals,
    label_signals,
    url_signals,
)

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "rules" / "exclusions.json"
CONFIG = load_file(CONFIG_DIR / "exclusions.yaml", ExclusionsConfig)
RULES = ExclusionRules.from_config(CONFIG)
CASES: list[dict[str, Any]] = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]


def _classify(case: dict[str, Any], rules: ExclusionRules = RULES) -> Verdict:
    return classify(
        url=case["url"],
        headline=case["headline"],
        labels=case["labels"],
        role=case["role"],
        rules=rules,
    )


# ---- Every fixture -----------------------------------------------------------------------


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_fixture_decision_and_reason(case: dict[str, Any]) -> None:
    verdict = _classify(case)
    assert verdict.decision == case["expect"]
    if case["expect"] == "drop":
        assert verdict.drop_reason == case["reason"]
    elif case["expect"] == "unsure":
        assert verdict.weak == (case["reason"],)
        assert verdict.strong == ()
        assert verdict.drop_reason is None
    else:
        assert verdict.strong == verdict.weak == ()
        assert verdict.drop_reason is None


@pytest.mark.parametrize(
    "case", [c for c in CASES if c["expect"] != "keep"], ids=lambda c: c["name"]
)
def test_every_exclusion_fixture_is_dropped_without_ai(case: dict[str, Any]) -> None:
    """FR-SRC-04: with AI unavailable (strict default), every excluded item is dropped."""
    reason = final_drop_reason(_classify(case), ai_type=None)
    assert reason is not None
    assert case["reason"] in reason


@pytest.mark.parametrize(
    "case", [c for c in CASES if c["expect"] == "drop"], ids=lambda c: c["name"]
)
@pytest.mark.parametrize("ai_type", [None, "news", "opinion"])
def test_ai_never_rescues_a_rules_drop(case: dict[str, Any], ai_type: str | None) -> None:
    assert final_drop_reason(_classify(case), ai_type=ai_type) == case["reason"]


@pytest.mark.parametrize(
    "case", [c for c in CASES if c["expect"] == "keep"], ids=lambda c: c["name"]
)
@pytest.mark.parametrize("ai_type", [None, "opinion"])
def test_near_misses_are_kept(case: dict[str, Any], ai_type: str | None) -> None:
    assert final_drop_reason(_classify(case), ai_type=ai_type) is None


# ---- Coverage of the config by the fixtures -----------------------------------------------


def _reasons(expect: str) -> set[str]:
    reasons: set[str] = set()
    for case in CASES:
        if case["expect"] == expect:
            reasons.update(case["reason"].split("+"))
    return reasons


def test_every_url_pattern_has_a_dropped_fixture() -> None:
    covered = _reasons("drop")
    missing = [p for p in CONFIG.url_path_patterns if f"url_pattern:{p}" not in covered]
    assert missing == []


def test_every_label_has_a_dropped_fixture() -> None:
    covered = _reasons("drop")
    missing = [label for label in CONFIG.labels if f"label:{label}" not in covered]
    assert missing == []


def test_every_clickbait_phrase_has_an_unsure_fixture() -> None:
    covered = _reasons("unsure")
    phrases = CONFIG.headline.clickbait_phrases
    missing = [p for p in phrases if f"headline_clickbait:{p}" not in covered]
    assert missing == []


def test_every_listicle_pattern_and_the_question_rule_have_fixtures() -> None:
    covered = _reasons("unsure")
    assert {"headline_question", "headline_listicle"} <= covered
    for pattern in CONFIG.headline.listicle_patterns:
        assert any(
            re.search(pattern, c["headline"].lstrip("\"'“ "))
            for c in CASES
            if c["expect"] == "unsure"
        ), pattern


# ---- Single rules ------------------------------------------------------------------------


def test_url_signals_list_every_match_in_config_order() -> None:
    assert url_signals("https://x.example/video/opinion/a", RULES) == (
        "url_pattern:/opinion/",
        "url_pattern:/video/",
    )


def test_videos_path_is_a_signal_like_video() -> None:
    assert url_signals("https://www.example-news.com/news/videos/atlas-clip", RULES) == (
        "url_pattern:/videos/",
    )
    assert "/videos/" in CONFIG.url_path_patterns


def test_url_without_path_has_no_signal() -> None:
    assert url_signals("https://opinion.example", RULES) == ()


def test_label_signals() -> None:
    assert label_signals(["Business", "Opinion / Analysis"], RULES) == (
        "label:opinion",
        "label:analysis",
    )
    assert label_signals([], RULES) == ()


@pytest.mark.parametrize(
    ("headline", "expected"),
    [
        ("Is it over?", ("headline_question",)),
        ("Is it over? ", ("headline_question",)),
        ("(Is it over?)", ("headline_question",)),
        ("Is it over?!", ("headline_question",)),
        ("Acme wins!", ()),
        ("?", ("headline_question",)),
        ("", ()),
        ("Acme raises $2bn", ()),
    ],
)
def test_question_rule(headline: str, expected: tuple[str, ...]) -> None:
    assert headline_signals(headline, RULES) == expected


def test_rules_follow_the_config_passed_in() -> None:
    config = ExclusionsConfig(
        url_path_patterns=["/blogs/"],
        labels=["satire"],
        headline=HeadlineExclusions(listicle_patterns=[], clickbait_phrases=["slams"]),
        unsure_batch_size=25,
        max_unsure_per_run=100,
    )
    rules = ExclusionRules.from_config(config)
    assert _classify(CASES[0], rules).decision == "keep"  # /opinion/ is not configured here
    verdict = classify(
        url="https://x.example/blogs/a",
        headline="Acme slams rival",
        labels=["Satire"],
        role="evidence",
        rules=rules,
    )
    assert verdict == Verdict(
        "drop", ("url_pattern:/blogs/", "label:satire"), ("headline_clickbait:slams",)
    )


# ---- Unsure items and the AI answer -------------------------------------------------------

UNSURE = Verdict("unsure", (), ("headline_question",))


@pytest.mark.parametrize(
    ("ai_type", "expected"),
    [
        ("news", None),
        (None, "unsure_no_ai:headline_question"),
        ("opinion", "gate_unsure:opinion"),
        ("analysis", "gate_unsure:analysis"),
        ("clickbait", "gate_unsure:clickbait"),
        ("other", "gate_unsure:other"),
    ],
)
def test_unsure_is_kept_only_when_ai_says_news(ai_type: str | None, expected: str | None) -> None:
    assert final_drop_reason(UNSURE, ai_type) == expected


# ---- Properties ---------------------------------------------------------------------------

_url_text = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-/?#=.%", max_size=60)
_headline = st.text(max_size=120)
_labels = st.lists(st.text(max_size=30), max_size=4)


@given(path=_url_text, headline=_headline, labels=_labels)
def test_discovery_never_gets_strong_signals(path: str, headline: str, labels: list[str]) -> None:
    verdict = classify(
        url=f"https://x.example/{path}",
        headline=headline,
        labels=labels,
        role="discovery",
        rules=RULES,
    )
    assert verdict.strong == ()


@given(path=_url_text, headline=_headline, labels=_labels)
def test_decision_matches_the_signals(path: str, headline: str, labels: list[str]) -> None:
    verdict = classify(
        url=f"https://x.example/{path}",
        headline=headline,
        labels=labels,
        role="evidence",
        rules=RULES,
    )
    if verdict.strong or len(verdict.weak) >= 2:
        assert verdict.decision == "drop"
        assert verdict.drop_reason
    elif verdict.weak:
        assert verdict.decision == "unsure"
    else:
        assert verdict.decision == "keep"
    # Strict by default: without AI only a clean item is kept.
    assert (final_drop_reason(verdict, None) is None) == (verdict.decision == "keep")


@given(headline=_headline, labels=_labels, extra=st.sampled_from(CONFIG.labels))
def test_adding_an_excluded_label_always_drops(
    headline: str, labels: list[str], extra: str
) -> None:
    verdict = classify(
        url="https://x.example/news/a",
        headline=headline,
        labels=[*labels, extra.upper()],
        role="evidence",
        rules=RULES,
    )
    assert verdict.decision == "drop"


@given(
    before=st.lists(st.from_regex(r"[a-z0-9]{1,8}", fullmatch=True), max_size=3),
    after=st.lists(st.from_regex(r"[a-z0-9]{1,8}", fullmatch=True), max_size=3),
    pattern=st.sampled_from(CONFIG.url_path_patterns),
)
def test_an_excluded_path_segment_anywhere_drops(
    before: list[str], after: list[str], pattern: str
) -> None:
    path = "/".join([*before, pattern.strip("/"), *after])
    verdict = classify(
        url=f"https://x.example/{path}",
        headline="Acme releases Atlas 2",
        labels=[],
        role="evidence",
        rules=RULES,
    )
    assert verdict.decision == "drop"
