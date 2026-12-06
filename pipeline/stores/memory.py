"""Story Memory store `memory/stories.json` (TRD §4.7, §10).

Kept 7 days (`retention_days` in `schedule.yaml`, FR-CON-04): `prune(now)` drops stories whose
`updated` time is older than that. A story that becomes big again later comes back as a new
story. Recovery ends with a rebuild from the Edition Archive (TRD §10.4, FR-BAK-03) when a
`rebuild` function is given.

Memory is a help, never a condition: `load`, `save_edition` and `prune` do not raise for a
missing, outdated or corrupt file, so it can never fail a build.
"""

import logging
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path

from pipeline.errors import StoreCorrupt, ValidationError
from pipeline.schemas import Fact, MemoryStory, Story, StoryMemory
from pipeline.stores.files import SnapshotSource, StoreFile, retention_cutoff

log = logging.getLogger(__name__)

MEMORY_FILE = "memory/stories.json"


def remember(
    memory: StoryMemory,
    stories: Iterable[Story],
    *,
    now: datetime,
    retention_days: int,
    max_facts: int,
) -> StoryMemory:
    """`memory` after an edition with these approved stories. Pure; a second call with the same
    stories changes nothing.

    Printed stories only (FR-CON-05 keeps Forming evidence elsewhere), by ID, without the brief.
    An Update keeps the facts of its earlier versions, up to `max_facts` in all, so an old fact
    that returns later is not taken for a new one. Stories past the retention time go.
    """
    kept = {story.id: story for story in memory.stories}
    for story in stories:
        if story.bar != "print":
            continue
        entry = MemoryStory.model_validate(story.model_dump(exclude={"brief"}))
        before = kept.get(story.id)
        if before is not None and story.status == "update":
            entry = _with_earlier_facts(entry, before, max_facts)
        kept[story.id] = entry
    cutoff = retention_cutoff(now, retention_days)
    return StoryMemory(
        schema_version=memory.schema_version,
        stories=[story for story in kept.values() if story.updated >= cutoff],
    )


def _with_earlier_facts(entry: MemoryStory, before: MemoryStory, max_facts: int) -> MemoryStory:
    texts = {fact.text for fact in entry.facts}
    earlier = [fact for fact in before.facts if fact.text not in texts]
    ids = {fact.id for fact in entry.facts}
    added: list[Fact] = []
    for fact in earlier[: max(0, max_facts - len(entry.facts))]:
        number, fact_id = 1, fact.id
        while fact_id in ids:  # fact IDs are unique only within one edition's story
            fact_id, number = f"e{number}", number + 1
        ids.add(fact_id)
        added.append(fact.model_copy(update={"id": fact_id}))
    item_ids = [*entry.item_ids, *(i for fact in added for i in fact.source_item_ids)]
    data = entry.model_dump()
    data["facts"] += [fact.model_dump() for fact in added]
    data["item_ids"] = list(dict.fromkeys(item_ids))
    return MemoryStory.model_validate(data)


class MemoryStore(StoreFile[StoryMemory]):
    def __init__(
        self,
        data_dir: Path,
        *,
        retention_days: int,
        max_facts: int,
        snapshot: SnapshotSource | None = None,
        rebuild: Callable[[], StoryMemory] | None = None,
    ) -> None:
        super().__init__(data_dir, MEMORY_FILE, StoryMemory, snapshot=snapshot, rebuild=rebuild)
        self.retention_days = retention_days
        self.max_facts = max_facts

    def load(self) -> StoryMemory:
        """The memory, recovered if needed; empty (every story is then New) if there is none."""
        try:
            return self.read()
        except (StoreCorrupt, ValidationError, OSError) as exc:
            log.warning("%s unusable, starting empty: %s", self.rel, exc)
            return StoryMemory(schema_version=1, stories=[])

    def save_edition(self, stories: Iterable[Story], now: datetime) -> bool:
        """Save an edition's approved stories (`remember`). False if the write failed."""
        before = self.load()
        after = remember(
            before,
            stories,
            now=now,
            retention_days=self.retention_days,
            max_facts=self.max_facts,
        )
        if after == before and self.exists():
            return True
        try:
            self.write(after)
        except (ValidationError, OSError) as exc:
            log.warning("%s not saved: %s", self.rel, exc)
            return False
        return True

    def prune(self, now: datetime) -> int:
        """Remove stories last updated more than `retention_days` ago; return how many."""
        cutoff = retention_cutoff(now, self.retention_days)
        memory = self.load()
        kept = [story for story in memory.stories if story.updated >= cutoff]
        removed = len(memory.stories) - len(kept)
        if removed:
            self.write(StoryMemory(schema_version=memory.schema_version, stories=kept))
        return removed
