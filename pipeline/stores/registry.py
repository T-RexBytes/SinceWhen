"""Source Registry store `registry/sources.json` (TRD §4.1, §4.7, §10).

Written by the Steward only; kept permanently. Besides the schema, a registry must hold at
least `registry_min_sources` sources (`stores.yaml`). The section evidence rule (FR-STW-03)
and the shrink limit are the Steward's checks, made before it calls `write()`.
"""

from pathlib import Path

from pipeline.schemas import Registry
from pipeline.stores.files import SnapshotSource, StoreFile

REGISTRY_FILE = "registry/sources.json"


class RegistryStore(StoreFile[Registry]):
    def __init__(
        self, data_dir: Path, *, min_sources: int, snapshot: SnapshotSource | None = None
    ) -> None:
        def check(registry: Registry, size: int) -> None:
            if len(registry.sources) < min_sources:
                raise ValueError(
                    f"registry has {len(registry.sources)} sources; at least {min_sources} "
                    "are required (stores.yaml registry_min_sources)"
                )

        super().__init__(data_dir, REGISTRY_FILE, Registry, check=check, snapshot=snapshot)
