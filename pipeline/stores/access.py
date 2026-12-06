"""Every store under one data folder, configured from `config/` (TRD §10.1, RunContext.stores).

Only `pipeline/stores/` touches the data folder (`./data`, the `data` branch).
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pipeline.config import Config
from pipeline.schemas import StoryMemory
from pipeline.stores.archive import ArchiveStore
from pipeline.stores.files import SnapshotSource
from pipeline.stores.ledger_store import LedgerStore
from pipeline.stores.logs import LogStore
from pipeline.stores.memory import MemoryStore
from pipeline.stores.registry import RegistryStore
from pipeline.stores.status import StatusStore


@dataclass(frozen=True)
class Stores:
    registry: RegistryStore
    memory: MemoryStore
    archive: ArchiveStore
    logs: LogStore
    ledger: LedgerStore
    status: StatusStore

    @classmethod
    def open(
        cls,
        data_dir: Path,
        config: Config,
        *,
        snapshot: SnapshotSource | None = None,
        rebuild_memory: Callable[[], StoryMemory] | None = None,
    ) -> "Stores":
        """`snapshot` and `rebuild_memory` are the last recovery steps (TRD §10.4); without
        them recovery stops after `.lkg`."""
        days = config.schedule.retention_days
        bounds = config.stores
        return cls(
            registry=RegistryStore(
                data_dir, min_sources=bounds.registry_min_sources, snapshot=snapshot
            ),
            memory=MemoryStore(
                data_dir,
                retention_days=days,
                max_facts=days * config.budget.max_facts_per_story,
                snapshot=snapshot,
                rebuild=rebuild_memory,
            ),
            archive=ArchiveStore(
                data_dir,
                retention_days=days,
                edition_max_bytes=bounds.edition_max_bytes,
                snapshot=snapshot,
            ),
            logs=LogStore(data_dir, retention_days=days, snapshot=snapshot),
            ledger=LedgerStore(data_dir, snapshot=snapshot),
            status=StatusStore(data_dir, snapshot=snapshot),
        )

    def prune(self, now: datetime) -> dict[str, int]:
        """Apply the 7-day rule to every store with retention, at commit time (TRD §10.3).

        `now` is `clock.now()` (UTC). Returns the number removed per store.
        """
        return {
            "memory": self.memory.prune(now),
            "archive": self.archive.prune(now),
            "logs": self.logs.prune(now),
        }
