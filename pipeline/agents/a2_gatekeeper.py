"""A2 Gatekeeper: keeps legitimate news items and tags copies (docs/blocks/a2-gatekeeper.md).

`gate(ctx, items, registry, embedder=...)` is the agent (TRD §5.2); it returns what happened as
well as the items, for the Orchestrator's Run Log entry. `run(ctx, items)` is the entry point
with the TRD signature: it reads the registry from the stores and uses the local embedding model.

Rules decide everything; the one AI job, `gate_unsure`, only settles items with a single weak
signal, and an item it cannot settle is dropped (strict by default). For each item, in order:

1. **Registry check**: a source no longer in the registry -> drop `not_in_registry`.
2. **Duplicates**: the same normalised URL is the same Item ID (TRD §3.5), and A1 keeps the same
   URL from two sources. Per ID the **earliest** copy is kept (ties: lowest `source_id`; a copy
   whose source is not in the registry never wins); the other copies are *removed from the
   list* and counted as `duplicate_url` drops. So the output never holds one ID twice, which
   A3 and the independence functions require (`independence._check_unique_ids`). It does not
   prefer the evidence copy: that is an open question for the owner.
3. **Exclusion rules** (`rules/exclusions.py`): strong signal -> drop; two weak signals -> drop;
   one weak signal -> unsure; discovery items get the headline rules only.
4. **Unsure items** go to the `gate_unsure` job in batches (`exclusions.yaml`
   `unsure_batch_size`); only `news` keeps one. With no AI (`ctx.no_ai`, `QuotaExhausted`, a
   failed call, no answer for an item, or no time left) the item is dropped. In M1 the job is
   `keep_unsure`, which says `news` for every item; the real job (T-M2-06) is passed as
   `unsure_gate`.
5. **Independence tags** (`rules/independence.py`): `republished_of` on every kept item, from
   wire credits and from headline + excerpt similarity (`grouping.yaml`).

The role of an item is never changed. Counting independent sources (A4) is not done here, so
no `evidence_owners` is needed.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from pipeline.context import RunContext
from pipeline.errors import ConfigError, ProviderError, QuotaExhausted
from pipeline.local_models import (
    CachedEmbedder,
    DiskCache,
    Embedder,
    SentenceTransformerEmbedder,
    Vector,
    cosine,
    model_cache_dir,
)
from pipeline.rules.exclusions import ExclusionRules, Verdict, classify, final_drop_reason
from pipeline.rules.independence import compile_wire_credits, tag_republished
from pipeline.schemas import Item, Registry
from pipeline.stores import Stores

__all__ = [
    "GateResult",
    "UnsureGate",
    "gate",
    "keep_unsure",
    "run",
]

# The `gate_unsure` job: given a batch of unsure items, the type of each by Item ID (PROMPTS.md
# §1: news, opinion, analysis, clickbait, entertainment, sponsored, other). It may raise
# `QuotaExhausted` or `ProviderError` when AI is unavailable, and may leave an item out.
UnsureGate = Callable[[RunContext, Sequence[Item]], Mapping[str, str]]

NEWS = "news"


def keep_unsure(ctx: RunContext, items: Sequence[Item]) -> dict[str, str]:
    """The M1 stand-in for `gate_unsure` (T-M1-09): every unsure item is `news`.

    T-M2-06 replaces it with the AI job, which is passed to `gate` instead.
    """
    return {item.id: NEWS for item in items}


@dataclass(frozen=True)
class GateResult:
    """A2's output and what happened, for the Run Log."""

    items: list[Item]
    items_in: int
    # Copies removed because another copy of the same URL was kept: not in `items`.
    duplicates: int = 0
    # Items the rules were unsure about, and `gate_unsure` calls made.
    unsure: int = 0
    ai_calls: int = 0

    @property
    def kept(self) -> list[Item]:
        """What A3 receives."""
        return [item for item in self.items if item.kept]

    def counts(self) -> dict[str, int]:
        """For the Run Log step `counts`."""
        kept = len(self.kept)
        return {
            "items_in": self.items_in,
            "kept": kept,
            "dropped": self.items_in - kept,
            "unsure": self.unsure,
            "republished": sum(1 for item in self.items if item.republished_of is not None),
            "ai_calls": self.ai_calls,
        }

    def drops(self) -> dict[str, int]:
        """For the Run Log step `drops`: drop reason -> items. Removed duplicates are counted
        as `duplicate_url`."""
        totals: dict[str, int] = {}
        for item in self.items:
            if item.drop_reason is not None:
                totals[item.drop_reason] = totals.get(item.drop_reason, 0) + 1
        if self.duplicates:
            totals["duplicate_url"] = totals.get("duplicate_url", 0) + self.duplicates
        return totals


def _dropped(item: Item, reason: str) -> Item:
    return item.model_copy(update={"kept": False, "drop_reason": reason})


# ---- Steps 1 and 2: registry and duplicates --------------------------------------------------


def _registry_and_duplicates(items: Sequence[Item], registry: Registry) -> tuple[list[Item], int]:
    """Steps 1 and 2: the items with one copy per ID (input order), and the copies removed."""
    in_registry = {source.id for source in registry.sources}
    best: dict[str, tuple[tuple[bool, str, str, int], int]] = {}
    for position, item in enumerate(items):
        # A copy from a source still in the registry beats one that is not; then the earliest
        # `published_at` (always UTC, so ISO text sorts as time); then the lowest source ID;
        # then input order.
        rank = (
            item.source_id not in in_registry,
            item.published_at.isoformat(),
            item.source_id,
            position,
        )
        if item.id not in best or rank < best[item.id][0]:
            best[item.id] = (rank, position)
    winners = {position for _, position in best.values()}
    result: list[Item] = []
    for position, item in enumerate(items):
        if position in winners:
            if item.kept and item.source_id not in in_registry:
                item = _dropped(item, "not_in_registry")
            result.append(item)
    return result, len(items) - len(result)


# ---- Step 4: the unsure items ----------------------------------------------------------------


def _ask_ai(
    ctx: RunContext, unsure: Sequence[Item], unsure_gate: UnsureGate, batch_size: int
) -> tuple[dict[str, str], int]:
    """The `gate_unsure` type of each unsure item the AI answered for, and the calls made.

    An item missing from the result has no answer: AI is unavailable (`--no-ai`, no quota, a
    failed call, no time left) or the job left it out.
    """
    types: dict[str, str] = {}
    calls = 0
    if ctx.no_ai:
        ctx.log.info("gate.no_ai", unsure=len(unsure))
        return types, calls
    for start in range(0, len(unsure), batch_size):
        batch = unsure[start : start + batch_size]
        if ctx.deadline_reached():
            ctx.log.warn("gate.deadline", "no time left", skipped=len(unsure) - start)
            break
        try:
            answer = unsure_gate(ctx, batch)
        except (QuotaExhausted, ProviderError) as exc:
            # Later batches would meet the same wall: the rest is dropped (strict by default).
            ctx.log.warn("gate.ai_unavailable", str(exc), error_type=type(exc).__name__)
            break
        calls += 1
        types.update((item.id, answer[item.id]) for item in batch if item.id in answer)
    return types, calls


# ---- Step 5: similarity ----------------------------------------------------------------------


class _EmbeddingSimilarity:
    """Cosine similarity of headline + excerpt. The kept items are embedded once, on first use
    (nothing is embedded when no pair is ever compared)."""

    def __init__(self, items: Sequence[Item], embedder: Embedder) -> None:
        self._items = [item for item in items if item.kept]
        self._embedder = embedder
        self._vectors: dict[str, Vector] | None = None

    def __call__(self, a: Item, b: Item) -> float:
        if self._vectors is None:
            texts = [f"{item.headline}\n{item.excerpt}" for item in self._items]
            vectors = self._embedder.embed(texts)
            self._vectors = {item.id: v for item, v in zip(self._items, vectors, strict=True)}
        return cosine(self._vectors[a.id], self._vectors[b.id])


# ---- The agent -------------------------------------------------------------------------------


def gate(
    ctx: RunContext,
    items: Sequence[Item],
    registry: Registry,
    *,
    embedder: Embedder,
    unsure_gate: UnsureGate = keep_unsure,
) -> GateResult:
    """Run the five steps of the module docstring over `items` (A1's output)."""
    if ctx.block != "a2_gatekeeper":
        ctx = ctx.for_step("a2_gatekeeper")
    cfg = ctx.config
    ctx.log.info("gate.start", items=len(items), sources=len(registry.sources))

    unique, duplicates = _registry_and_duplicates(items, registry)

    rules = ExclusionRules.from_config(cfg.exclusions)
    decided: dict[str, Item] = {}
    unsure: list[tuple[Item, Verdict]] = []
    for item in unique:
        if not item.kept:
            continue
        verdict = classify(
            url=item.url, headline=item.headline, labels=item.labels, role=item.role, rules=rules
        )
        if verdict.decision == "drop":
            decided[item.id] = _dropped(item, verdict.drop_reason or "")
        elif verdict.decision == "unsure":
            unsure.append((item, verdict))

    types, calls = _ask_ai(
        ctx, [item for item, _ in unsure], unsure_gate, cfg.exclusions.unsure_batch_size
    )
    for item, verdict in unsure:
        reason = final_drop_reason(verdict, types.get(item.id))
        if reason is not None:
            decided[item.id] = _dropped(item, reason)

    judged = [decided.get(item.id, item) for item in unique]
    tagged = tag_republished(
        judged,
        similarity=_EmbeddingSimilarity(judged, embedder),
        threshold=cfg.grouping.republished_similarity,
        wire_credits=compile_wire_credits(cfg.grouping.wire_credits),
    )
    result = GateResult(
        items=tagged, items_in=len(items), duplicates=duplicates, unsure=len(unsure), ai_calls=calls
    )
    ctx.log.info(
        "gate.end",
        kept=len(result.kept),
        dropped=result.drops(),
        unsure=result.unsure,
        ai_calls=result.ai_calls,
    )
    return result


def _default_embedder(ctx: RunContext) -> Embedder:
    """The pinned local embedding model with its on-disk cache (TRD §1.1)."""
    cache_dir = model_cache_dir()
    return CachedEmbedder(
        SentenceTransformerEmbedder(ctx.config.models, cache_dir),
        DiskCache(cache_dir, namespace="embeddings"),
    )


def run(ctx: RunContext, inp: list[Item]) -> list[Item]:
    """The agent entry point (TRD §5.2): every item, kept or dropped, one per Item ID."""
    stores = ctx.stores
    if not isinstance(stores, Stores):
        raise ConfigError("A2 Gatekeeper needs the stores to read the registry")
    return gate(ctx, inp, stores.registry.read(), embedder=_default_embedder(ctx)).items
