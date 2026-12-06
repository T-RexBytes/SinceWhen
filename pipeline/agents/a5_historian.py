"""A5 Historian: continuity, updates and timelines (docs/blocks/a5-historian.md).

Compares today's candidates with the stories printed in the last 7 days and marks each one New,
Update or repeat. It never changes a candidate: Print/Forming stays exactly as A4 decided.

**Match.** Same story if the event text is close enough to the printed headline (or one of its
source titles) and enough key entities are shared, or if enough of today's evidence articles were
already printed with it (`grouping.yaml` `memory_match`). Close texts whose headlines each name
something the other side does not ("recall in Texas", "recall in Ohio") are two events. Anything
less than a match is New.

**What is new** for a matched story:

- *Facts on both sides*: the fact rules and the `new_facts` job (block doc steps 4 to 7).
- *Otherwise* (a paper without AI has no facts, and facts with nothing stored to compare with
  prove no change): articles not printed before must carry, in their headlines, the same figure or
  name that the printed version does not have. A Print story needs it from two independent
  evidence owners, as a confirmed fact would (FR-BAR-04); a Forming card from one. Such a story is
  New and unlinked, never an Update. The rest are repeats, each one logged with its headline.
"""

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import datetime

from pipeline.agents.a4_verifier import VerifiedCandidate
from pipeline.ai.jobs import NewFacts, new_facts_values
from pipeline.clock import edition_key_at
from pipeline.context import RunContext
from pipeline.errors import DeadlineReached, ProviderError, QuotaExhausted
from pipeline.local_models import Embedder, EntityExtractor
from pipeline.local_models.embed import Vector, cosine
from pipeline.rules.entities import EntityMatcher, capitalised_names, normalise_name
from pipeline.rules.independence import compile_wire_credits, independent_count
from pipeline.rules.numbers import Quantity, find_quantities, quantities_equal, word_figure_spans
from pipeline.schemas import Fact, Item, MemoryStory, Registry, StoryMemory
from pipeline.schemas.story import MIN_PLACES_TO_PRINT, StoryStatus, TimelineEntry
from pipeline.stores import retention_cutoff

__all__ = ["Continuity", "HistoryResult", "Repeat", "run"]


@dataclass(frozen=True, slots=True)
class Continuity:
    """What the Story of one kept candidate takes from its history.

    A New story has no timeline yet: its one entry is the headline it is printed with (TRD §4.4).
    `first_seen` is set for an Update only.
    """

    story_id: str
    status: StoryStatus = "new"
    timeline: tuple[TimelineEntry, ...] = ()
    previous_edition: str | None = None
    first_seen: datetime | None = None


@dataclass(frozen=True, slots=True)
class Repeat:
    candidate_id: str
    story_id: str  # the printed story it repeats
    headline: str
    unseen_articles: int  # evidence articles that were not printed with it


@dataclass(frozen=True, slots=True)
class HistoryResult:
    kept: tuple[VerifiedCandidate, ...]  # unchanged, in input order
    stories: Mapping[str, Continuity]  # by candidate ID, one for each of `kept`
    repeats: tuple[Repeat, ...] = ()
    matched: int = 0
    ai_calls: int = 0

    @property
    def updates(self) -> frozenset[str]:
        """Candidate IDs of the Updates, for A6's `updates_of_important`."""
        return frozenset(c for c, story in self.stories.items() if story.status == "update")

    def counts(self) -> dict[str, int]:
        return {
            "matched": self.matched,
            "updates": len(self.updates),
            "new": len(self.stories) - len(self.updates),
        }


@dataclass(frozen=True, slots=True)
class _Printed:
    story: MemoryStory
    vectors: tuple[Vector, ...]  # of the headline and the source titles
    entities: frozenset[str]
    names: tuple[str, ...]  # the model's names in the headline
    text: str  # everything memory says about it


def _printed_in(story: MemoryStory) -> str:
    """The edition that last printed `story`: its newest timeline entry is made at print time."""
    return edition_key_at(story.timeline[0].at if story.timeline else story.updated)


# ---- Facts ----------------------------------------------------------------------------------


def _same_figure(a: Quantity, b: Quantity) -> bool:
    """Equal figures. "15 dead" and "15 people" count as equal: a unit word is not news."""
    return quantities_equal(a, b) or (a.low, a.high) == (b.low, b.high)


def _has_figure(figure: Quantity, among: Iterable[Quantity]) -> bool:
    return any(_same_figure(figure, other) for other in among)


def _word_figures(text: str) -> set[str]:
    folded = " ".join(text.casefold().split())
    return {folded[start:end] for start, end in word_figure_spans(folded)}


def _same_fact(a: Fact, b: Fact, matcher: EntityMatcher) -> bool:
    """The same entities and equal numbers (block doc step 6)."""
    if {matcher.resolve(e) for e in a.entities} != {matcher.resolve(e) for e in b.entities}:
        return False
    if {(v.value, v.unit) for v in a.values} != {(v.value, v.unit) for v in b.values}:
        return False
    if _word_figures(a.text) != _word_figures(b.text):
        return False
    in_a, in_b = find_quantities(a.text), find_quantities(b.text)
    if not in_a or not in_b:
        return not in_a and not in_b and a.value == b.value
    return all(_has_figure(q, in_b) for q in in_a) and all(_has_figure(q, in_a) for q in in_b)


def _adds_figure_or_name(fact: Fact, stored: Sequence[Fact], matcher: EntityMatcher) -> bool:
    """The rule without AI (block doc step 7): a number or an entity that memory does not have."""
    text = "\n".join(f.text for f in stored)
    names = {matcher.resolve(e) for f in stored for e in f.entities}
    for name in fact.entities:
        if matcher.resolve(name) not in names and not matcher.mentions(text, name):
            return True
    figures = find_quantities(fact.text)
    known = [q for f in stored for q in find_quantities(f.text)]
    if any(not _has_figure(q, known) for q in figures):
        return True
    if not figures and fact.value is not None:
        return all(f.value != fact.value for f in stored)
    return bool(_word_figures(fact.text) - _word_figures(text))


def _change_text(new: Sequence[Fact], summary: str | None, matcher: EntityMatcher) -> str:
    """The timeline text. The AI's summary is used only if every new fact is confirmed and its
    names and figures are all in them; otherwise the first new fact, with its claimant."""
    source = "\n".join(fact.text for fact in new)
    if summary is not None and all(fact.label == "confirmed" for fact in new):
        figures = find_quantities(source)
        if (
            all(any(quantities_equal(q, f) for f in figures) for q in find_quantities(summary))
            and _word_figures(summary) <= _word_figures(source)
            and all(matcher.mentions(source, name) for name in capitalised_names(summary, ["the"]))
        ):
            return summary
    order = {"confirmed": 0, "claim": 1, "figures_differ": 2}
    fact = min(new, key=lambda f: order[f.label])
    if fact.label == "claim":
        return f"{fact.claimed_by}: {fact.text}"
    return fact.text if fact.label == "confirmed" else f"Figures differ: {fact.text}"


# ---- The step -------------------------------------------------------------------------------


@dataclass
class _Historian:
    ctx: RunContext
    items: Mapping[str, Item]
    evidence_owners: AbstractSet[str]
    extractor: EntityExtractor
    matcher: EntityMatcher
    printed: Sequence[_Printed]
    ai_calls: int = 0

    def evidence(self, candidate: VerifiedCandidate) -> list[Item]:
        members = (self.items[i] for i in candidate.item_ids)
        return [item for item in members if item.role == "evidence"]

    def unseen(self, candidate: VerifiedCandidate, matched: Sequence[MemoryStory]) -> list[Item]:
        printed = {item_id for story in matched for item_id in story.item_ids}
        return [item for item in self.evidence(candidate) if item.id not in printed]

    def matches(self, candidate: VerifiedCandidate, vector: Vector) -> list[tuple[float, _Printed]]:
        """The printed stories that are the same event, best first."""
        rule = self.ctx.config.grouping.memory_match
        evidence = self.evidence(candidate)
        texts = [candidate.event_hint, *(item.headline for item in evidence)]
        entities = _entities(texts, self.extractor, self.matcher)
        names = _names(candidate.event_hint, self.extractor)
        today = "\n".join(texts)
        found: list[tuple[float, _Printed]] = []
        for printed in self.printed:
            seen = sum(item.id in printed.story.item_ids for item in evidence)
            overlap = seen / len(evidence) if evidence else 0.0
            similarity = max(cosine(vector, other) for other in printed.vectors)
            close = (
                similarity >= rule.similarity
                and len(entities & printed.entities) >= rule.min_shared_entities
                and not (
                    any(_lacks(printed.text, name, self.matcher) for name in names)
                    and any(_lacks(today, name, self.matcher) for name in printed.names)
                )
            )
            if close or overlap >= rule.same_articles:
                found.append((similarity + overlap, printed))
        return sorted(found, key=lambda m: (-m[0], -m[1].story.updated.timestamp(), m[1].story.id))

    def new_facts(
        self, candidate: VerifiedCandidate, best: MemoryStory, stored: Sequence[Fact]
    ) -> str | None:
        """What changed, as timeline text, or None if nothing did."""
        fresh = [
            fact
            for fact in candidate.facts
            if not any(_same_fact(fact, old, self.matcher) for old in stored)
        ]
        if not fresh:
            return None
        summary: str | None = None
        answer = self.ask(candidate, best, stored)
        if answer is None:
            new = [
                fact
                for fact in fresh
                if fact.label == "confirmed" and _adds_figure_or_name(fact, stored, self.matcher)
            ]
        else:
            named = answer.new_fact_ids if answer.has_new_facts else []
            new = [fact for fact in fresh if fact.id in named]
            summary = answer.summary_of_change
        return _change_text(new, summary, self.matcher) if new else None

    def ask(
        self, candidate: VerifiedCandidate, best: MemoryStory, stored: Sequence[Fact]
    ) -> NewFacts | None:
        """The `new_facts` answer, or None when no AI can give one."""
        if self.ctx.no_ai:
            return None
        values = new_facts_values(
            headline_previous=best.headline,
            stored=[{"id": f"s{n}", "text": fact.text} for n, fact in enumerate(stored, 1)],
            today=[{"id": fact.id, "text": fact.text} for fact in candidate.facts],
        )
        try:
            outcome = self.ctx.ai.run("new_facts", values, deadline=self.ctx.step_deadline)
        except (QuotaExhausted, ProviderError, DeadlineReached) as exc:
            self.ctx.log.warn("history.ai_unavailable", error=type(exc).__name__)
            return None
        self.ai_calls += outcome.calls
        return outcome.output if isinstance(outcome.output, NewFacts) else None

    def new_in_headlines(
        self, candidate: VerifiedCandidate, matched: Sequence[MemoryStory]
    ) -> bool:
        """Whether unprinted articles agree on a figure or name the printed versions lack."""
        unseen = self.unseen(candidate, matched)
        if not unseen:
            return False
        needed = MIN_PLACES_TO_PRINT if candidate.bar == "print" else 1
        known = [text for story in matched for text in _known_texts(story)]
        wire_credits = compile_wire_credits(self.ctx.config.grouping.wire_credits)

        def enough(stating: Sequence[Item]) -> bool:
            count = independent_count(
                stating,
                wire_credits=wire_credits,
                evidence_owners=self.evidence_owners,
                lookup=self.items,
                copies=candidate.copies,
            )
            return count >= needed

        # An older article with another figure (an earlier death toll) is not a development.
        last = max(story.updated for story in matched)
        later = [(i, find_quantities(i.headline)) for i in unseen if i.published_at > last]
        known_figures = [q for text in known for q in find_quantities(text)]
        for figure in (q for _, figures in later for q in figures):
            if not _has_figure(figure, known_figures) and enough(
                [item for item, figures in later if _has_figure(figure, figures)]
            ):
                return True

        known_text = "\n".join(known)
        extracted = self.extractor.extract([item.headline for item in unseen])
        for name in dict.fromkeys(entity.text for entities in extracted for entity in entities):
            if _lacks(known_text, name, self.matcher) and enough(
                [item for item in unseen if self.matcher.mentions(item.headline, name)]
            ):
                return True
        return False


def _known_texts(story: MemoryStory) -> list[str]:
    return [
        story.headline,
        *story.bullets,
        *(ref.title for ref in story.sources),
        *(entry.text for entry in story.timeline),
        *(fact.text for fact in story.facts),
    ]


def _names(text: str, extractor: EntityExtractor) -> tuple[str, ...]:
    return tuple(entity.text for entity in extractor.extract([text])[0])


def _lacks(text: str, name: str, matcher: EntityMatcher) -> bool:
    """Whether `text` neither mentions `name` nor has all of its words."""
    if matcher.mentions(text, name):
        return False
    return not set(normalise_name(name).split()) <= set(normalise_name(text).split())


def _entities(
    texts: Sequence[str], extractor: EntityExtractor, matcher: EntityMatcher
) -> frozenset[str]:
    found = extractor.extract(texts)
    return frozenset(
        key
        for text, entities in zip(texts, found, strict=True)
        for key in matcher.key_entities(text, entities)
    )


def _new_id(candidate: VerifiedCandidate, edition_key: str, taken: AbstractSet[str]) -> str:
    """The candidate's own ID, or another stable one if a printed story already has it."""
    story_id = candidate.candidate_id[:10]
    salt = 0
    while story_id in taken:
        seed = f"{candidate.candidate_id}|{edition_key}|{salt}"
        story_id = hashlib.sha256(seed.encode()).hexdigest()[:10]
        salt += 1
    return story_id


def run(
    ctx: RunContext,
    inp: Iterable[VerifiedCandidate],
    items: Iterable[Item],
    registry: Registry,
    memory: StoryMemory,
    *,
    embedder: Embedder,
    extractor: EntityExtractor,
) -> HistoryResult:
    """Mark each of A4's candidates New, Update or repeat. `memory` is `stores.memory.load()`.

    Only printed stories inside the retention time count (FR-CON-04). Stories this same edition
    saved do not: building an edition again must not drop everything as a repeat.
    """
    if ctx.block != "a5_historian":
        ctx = ctx.for_step("a5_historian")
    candidates = list(inp)
    now = ctx.now()
    cutoff = retention_cutoff(now, ctx.config.schedule.retention_days)
    matcher = EntityMatcher.from_config(ctx.config.aliases)
    printed: list[_Printed] = []
    for story in memory.stories:
        if story.bar != "print" or story.updated < cutoff or _printed_in(story) == ctx.edition_key:
            continue
        texts = list(dict.fromkeys([story.headline, *(ref.title for ref in story.sources)]))
        names = {matcher.resolve(e) for fact in story.facts for e in fact.entities} - {""}
        keys = _entities(texts, extractor, matcher) | names
        printed.append(
            _Printed(
                story=story,
                vectors=tuple(embedder.embed(texts)),
                entities=keys,
                names=_names(story.headline, extractor),
                text="\n".join(_known_texts(story)),
            )
        )

    historian = _Historian(
        ctx=ctx,
        items={item.id: item for item in items},
        evidence_owners={s.owner_group for s in registry.sources if s.role == "evidence"},
        extractor=extractor,
        matcher=matcher,
        printed=printed,
    )
    found: dict[str, list[tuple[float, _Printed]]] = {}
    if printed and candidates:
        vectors = embedder.embed([c.event_hint for c in candidates])
        for candidate, vector in zip(candidates, vectors, strict=True):
            found[candidate.candidate_id] = historian.matches(candidate, vector)

    # The closest candidate goes first: one printed story gets at most one Update per edition.
    def closeness(candidate: VerifiedCandidate) -> tuple[float, str]:
        matches = found.get(candidate.candidate_id)
        return (-matches[0][0] if matches else 0.0, candidate.candidate_id)

    stories: dict[str, Continuity] = {}
    repeats: list[Repeat] = []
    taken = {p.story.id for p in printed}
    updated: set[str] = set()
    for candidate in sorted(candidates, key=closeness):
        cid = candidate.candidate_id
        matched = [p.story for _, p in found.get(cid, [])]
        if matched:
            best = matched[0]
            # Facts prove a change only against stored facts, and without AI only if confirmed.
            comparable = (
                candidate.bar == "print"
                and bool(best.facts)
                and any(fact.label == "confirmed" or not ctx.no_ai for fact in candidate.facts)
            )
            change: str | None = None
            if comparable:
                stored = [fact for story in matched for fact in story.facts]
                change = historian.new_facts(candidate, best, stored)
                is_new = change is not None
            else:
                is_new = historian.new_in_headlines(candidate, matched)
            if not is_new:
                unseen = len(historian.unseen(candidate, matched))
                repeat = Repeat(cid, best.id, candidate.event_hint[:100], unseen)
                repeats.append(repeat)
                ctx.log.info(
                    "history.repeat",
                    story=best.id,
                    headline=repeat.headline,
                    unseen_articles=unseen,
                )
                continue
            if change is not None and best.important and best.id not in updated:
                updated.add(best.id)
                at = max([now, *(entry.at for entry in best.timeline[:1])])
                stories[cid] = Continuity(
                    story_id=best.id,
                    status="update",
                    timeline=(TimelineEntry(at=at, text=change), *best.timeline),
                    previous_edition=_printed_in(best),
                    first_seen=best.first_seen,
                )
                continue
        story_id = _new_id(candidate, ctx.edition_key, taken)
        taken.add(story_id)
        stories[cid] = Continuity(story_id=story_id)

    result = HistoryResult(
        kept=tuple(c for c in candidates if c.candidate_id in stories),
        stories=stories,
        repeats=tuple(repeats),
        matched=sum(bool(m) for m in found.values()),
        ai_calls=historian.ai_calls,
    )
    ctx.log.info(
        "history.end",
        matched=result.matched,
        updates=len(result.updates),
        repeats_dropped=len(repeats),
        new=len(stories) - len(result.updates),
    )
    return result
