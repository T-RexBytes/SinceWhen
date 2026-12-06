"""A3 Grouper: groups items about one event into candidates (docs/blocks/a3-grouper.md).

One event = one story (FR-CNT-09). The agent embeds each kept item, finds its key entities, and
hands the vectors and entity keys to `rules/grouping.py`, which decides every pair it can.

The `group_confirm` AI job (T-M2-06) is not wired in yet: every doubtful group is settled by
keeping its clusters apart, which is the rule when the AI is unavailable (never merge on
doubt). The `uncertain_groups` count in `group.end` shows how many doubts were settled that way.
`ai_calls` is therefore always 0 for now.

The Grouper decides nothing about truth, importance or independence: a candidate is only a set
of items that report one event. Counting independent sources is A4's job.
"""

import hashlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from pipeline.config import Config
from pipeline.context import RunContext
from pipeline.local_models import Embedder, EntityExtractor
from pipeline.rules.entities import EntityMatcher
from pipeline.rules.grouping import Grouping, GroupItem, group_items
from pipeline.schemas import Item

__all__ = ["Candidate", "GroupResult", "group", "run"]


@dataclass(frozen=True, slots=True)
class Candidate:
    """One event and the items that report it (docs/blocks/a3-grouper.md).

    `item_ids` are oldest first. `candidate_id` is the first 12 hex characters of the SHA-256
    of the item IDs, so the same items always give the same ID.
    """

    candidate_id: str
    item_ids: tuple[str, ...]
    event_hint: str


@dataclass(frozen=True, slots=True)
class GroupResult:
    candidates: tuple[Candidate, ...]
    grouping: Grouping
    ai_calls: int


def _candidate_id(item_ids: Sequence[str]) -> str:
    return hashlib.sha256("\n".join(item_ids).encode("utf-8")).hexdigest()[:12]


def _event_hint(cluster: Sequence[str], by_id: dict[str, Item]) -> str:
    """The headline of the earliest evidence item, or of the earliest item if none is evidence."""
    members = [by_id[i] for i in cluster]  # oldest first
    evidence = [item for item in members if item.role == "evidence"]
    return (evidence or members)[0].headline


def _text(item: Item) -> str:
    return f"{item.headline} {item.excerpt}".strip()


def group(
    items: Iterable[Item],
    config: Config,
    embedder: Embedder,
    extractor: EntityExtractor,
    on_before_model: Callable[[], None] | None = None,
) -> GroupResult:
    """Group the kept items into candidates, with the AI unavailable (see the module doc)."""
    kept = sorted((item for item in items if item.kept), key=lambda i: (i.published_at, i.id))
    by_id = {item.id: item for item in kept}
    if len(by_id) != len(kept):
        raise ValueError("an item ID appears more than once")
    texts = [_text(item) for item in kept]
    if on_before_model:
        on_before_model()
    vectors = embedder.embed(texts) if texts else []
    if on_before_model:
        on_before_model()
    found = extractor.extract(texts) if texts else []
    matcher = EntityMatcher.from_config(config.aliases)
    group_items_in = [
        GroupItem(
            item.id,
            vector,
            item.published_at,
            matcher.key_entities(text, entities),
            headline=item.headline,
            excerpt=item.excerpt,
            named_entities=tuple((entity, matcher.resolve(entity.text)) for entity in entities),
        )
        for item, text, vector, entities in zip(kept, texts, vectors, found, strict=True)
    ]
    grouping = group_items(group_items_in, config.grouping)
    # Doubtful groups stay as the separate clusters `group_items` already made.
    candidates = tuple(
        Candidate(_candidate_id(cluster), cluster, _event_hint(cluster, by_id))
        for cluster in grouping.clusters
    )
    return GroupResult(candidates, grouping, ai_calls=0)


def run(
    ctx: RunContext, inp: Iterable[Item], embedder: Embedder, extractor: EntityExtractor
) -> list[Candidate]:
    """The agent entry point (TRD §5.2): the kept items as candidate stories."""
    if ctx.block != "a3_grouper":
        ctx = ctx.for_step("a3_grouper")
    items = list(inp)
    result = group(items, ctx.config, embedder, extractor, on_before_model=ctx.check_deadline)
    ctx.log.info(
        "group.end",
        items=sum(1 for item in items if item.kept),
        candidates=len(result.candidates),
        uncertain_groups=len(result.grouping.doubtful),
        ai_calls=result.ai_calls,
    )
    return list(result.candidates)
