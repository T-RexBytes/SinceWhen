"""Store access layer: the only code that touches ./data (TRD §10).

Every write is validate-then-swap with a last-known-good `.lkg` copy (FR-BAK-01); every read
validates and recovers a corrupt store (FR-BAK-04); `Stores.prune(now)` applies the 7-day rule
(FR-CON-04). The Orchestrator opens the stores with `Stores.open(data_dir, config)`, calls
`recover_all()` at build start and `Stores.prune(clock.now())` before the commit.
"""

from pipeline.stores.access import Stores
from pipeline.stores.archive import ArchiveStore
from pipeline.stores.errors import StoreCorrupt, ValidationError
from pipeline.stores.files import Recovery, SnapshotSource, StoreFile, retention_cutoff
from pipeline.stores.ledger_store import LedgerStore
from pipeline.stores.logs import LogStore
from pipeline.stores.memory import MemoryStore
from pipeline.stores.recovery import recover_all
from pipeline.stores.registry import RegistryStore
from pipeline.stores.status import StatusStore

__all__ = [
    "ArchiveStore",
    "LedgerStore",
    "LogStore",
    "MemoryStore",
    "Recovery",
    "RegistryStore",
    "SnapshotSource",
    "StatusStore",
    "StoreCorrupt",
    "StoreFile",
    "Stores",
    "ValidationError",
    "recover_all",
    "retention_cutoff",
]
