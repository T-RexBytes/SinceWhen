"""A3 Grouper on fixtures (T-M1-12, FR-CNT-09, docs/blocks/a3-grouper.md).

The deterministic fake models stand in for the real ones, so no model is loaded and nothing
touches the network. `fixtures/grouping/items.json` holds one event reported by five outlets
(one of them a discovery source), a lawsuit about the same product, an unrelated item and a late
repeat of the first event.
"""

import io
import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from pipeline.agents.a3_grouper import Candidate, group, run
from pipeline.clock import FrozenClock
from pipeline.config import Config, load_config
from pipeline.context import RunContext
from pipeline.local_models.fakes import FakeEmbedder, FakeEntityExtractor
from pipeline.schemas import Item

ROOT = Path(__file__).resolve().parent.parent
RAW = json.loads((ROOT / "fixtures" / "grouping" / "items.json").read_text(encoding="utf-8"))
CONFIG: Config = load_config()
START = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
KNOWN = {"OpenAI": "ORG", "GPT-5": "PRODUCT", "Authors Guild": "ORG"}


def make(raw: dict[str, object], *, kept: bool = True) -> Item:
    url = str(raw["url"])
    return Item(
        id=sha256(url.encode()).hexdigest()[:12],
        source_id=str(raw["source_id"]),
        role=raw["role"],  # type: ignore[arg-type]
        url=url,
        headline=str(raw["headline"]),
        excerpt=str(raw["excerpt"]),
        published_at=START + timedelta(hours=float(str(raw["hours"]))),
        owner_group=str(raw["owner_group"]),
        republished_of=None,
        kept=kept,
        drop_reason=None if kept else "excluded",
        section_hints=[],
        labels=[],
    )


ITEMS = {str(r["n"]): make(r) for r in RAW}


def do_group(items: list[Item]) -> list[Candidate]:
    result = group(items, CONFIG, FakeEmbedder(), FakeEntityExtractor(KNOWN))
    return list(result.candidates)


def ids(*names: str) -> tuple[str, ...]:
    return tuple(ITEMS[n].id for n in names)


def test_duplicate_event_from_five_outlets_is_one_candidate() -> None:
    found = do_group([ITEMS[n] for n in ("r1", "r2", "r3", "r4", "r5")])
    assert len(found) == 1
    assert found[0].item_ids == ids("r1", "r2", "r3", "r4", "r5")


def test_related_but_different_events_stay_apart() -> None:
    found = do_group([ITEMS[n] for n in ("r1", "r2", "l1", "l2")])
    assert sorted(c.item_ids for c in found) == sorted([ids("r1", "r2"), ids("l1", "l2")])


def test_whole_fixture_groups_into_expected_stories() -> None:
    found = do_group(list(ITEMS.values()))
    assert {c.item_ids for c in found} == {
        ids("r1", "r2", "r3", "r4", "r5"),
        ids("l1", "l2"),
        ids("u1"),
        ids("late"),
    }


def test_event_hint_is_earliest_evidence_headline() -> None:
    first = do_group([ITEMS[n] for n in ("r5", "r2", "r3")])[0]
    assert first.event_hint == ITEMS["r2"].headline  # r5 is discovery, r2 the earliest evidence


def test_event_hint_falls_back_to_earliest_item_without_evidence() -> None:
    only = do_group([ITEMS["r5"]])[0]
    assert only.event_hint == ITEMS["r5"].headline


def test_dropped_items_are_ignored() -> None:
    dropped = make(RAW[0], kept=False)
    assert do_group([dropped]) == []


def test_empty_input() -> None:
    assert do_group([]) == []


def test_duplicate_item_id_is_refused() -> None:
    with pytest.raises(ValueError, match="more than once"):
        do_group([ITEMS["r1"], ITEMS["r1"]])


def test_uncertain_pair_is_kept_separate_without_ai() -> None:
    # Same words, so very similar, but no shared name: rules do not decide it.
    a = make({**RAW[7], "n": "x1", "url": "https://a.example.com/x1"})
    b = make({**RAW[7], "n": "x2", "url": "https://b.example.com/x2", "hours": 3.5})
    a2 = a.model_copy(update={"headline": "Rains arrive early in the south"})
    b2 = b.model_copy(update={"headline": "Early rains arrive in the south"})
    result = group([a2, b2], CONFIG, FakeEmbedder(), FakeEntityExtractor(KNOWN))
    assert len(result.candidates) == 2
    assert result.ai_calls == 0
    assert len(result.grouping.doubtful) >= 1


def test_same_input_same_output_in_any_order() -> None:
    items = list(ITEMS.values())
    forward = do_group(items)
    assert do_group(list(reversed(items))) == forward
    assert do_group(items) == forward


def test_candidate_ids_are_stable_and_unique() -> None:
    found = do_group(list(ITEMS.values()))
    assert len({c.candidate_id for c in found}) == len(found)
    assert all(len(c.candidate_id) == 12 for c in found)
    assert [c.candidate_id for c in do_group(list(ITEMS.values()))] == [
        c.candidate_id for c in found
    ]


def test_run_logs_group_end() -> None:
    stream = io.StringIO()
    ctx = RunContext.create(
        "2026-12-04-morning",
        config=CONFIG,
        stores=object(),
        ai=None,  # type: ignore[arg-type]
        clock=FrozenClock(START),
        log_stream=stream,
    ).for_step("a3_grouper")
    out = run(ctx, list(ITEMS.values()), FakeEmbedder(), FakeEntityExtractor(KNOWN))
    assert len(out) == 4
    line = json.loads(next(ln for ln in stream.getvalue().splitlines() if '"group.end"' in ln))
    assert line["data"] == {"items": 9, "candidates": 4, "uncertain_groups": 0, "ai_calls": 0}


def test_candidate_id_is_a_known_literal_and_ignores_input_order() -> None:
    items = [ITEMS[n] for n in ("r1", "r2", "r3", "r4", "r5")]
    expected = "38eabce65cb6"
    assert do_group(items)[0].candidate_id == expected
    assert do_group(list(reversed(items)))[0].candidate_id == expected


def test_run_logs_under_a3_grouper_when_given_another_step_context() -> None:
    stream = io.StringIO()
    ctx = RunContext.create(
        "2026-12-04-morning",
        config=CONFIG,
        stores=object(),
        ai=None,  # type: ignore[arg-type]
        clock=FrozenClock(START),
        log_stream=stream,
    ).for_step("a1_collector")
    run(ctx, list(ITEMS.values()), FakeEmbedder(), FakeEntityExtractor(KNOWN))
    line = json.loads(next(ln for ln in stream.getvalue().splitlines() if '"group.end"' in ln))
    assert line["block"] == "a3_grouper"
