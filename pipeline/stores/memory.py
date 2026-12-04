"""Story Memory store `memory/stories.json` (TRD §4.7, §10).

Kept 7 days (`retention_days` in `schedule.yaml`, FR-CON-04): `prune(now)` drops stories whose
`updated` time is older than that. A story that becomes big again later comes back as a new
story. Recovery ends with a rebuild from the Edition Archive (TRD §10.4, FR-BAK-03) when a
`rebuild` function is given.
"""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from pipeline.schemas import StoryMemory
from pipeline.stores.files import SnapshotSource, StoreFile, retention_cutoff

MEMORY_FILE = "memory/stories.json"


class MemoryStore(StoreFile[StoryMemory]):
    def __init__(
        self,
        data_dir: Path,
        *,
        retention_days: int,
        snapshot: SnapshotSource | None = None,
        rebuild: Callable[[], StoryMemory] | None = None,
    ) -> None:
        super().__init__(data_dir, MEMORY_FILE, StoryMemory, snapshot=snapshot, rebuild=rebuild)
        self.retention_days = retention_days

    def prune(self, now: datetime) -> int:
        """Remove stories last updated more than `retention_days` ago; return how many."""
        cutoff = retention_cutoff(now, self.retention_days)
        memory = self.read()
        kept = [story for story in memory.stories if story.updated >= cutoff]
        removed = len(memory.stories) - len(kept)
        if removed:
            self.write(StoryMemory(schema_version=memory.schema_version, stories=kept))
        return removed
