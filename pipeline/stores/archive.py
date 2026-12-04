"""Edition Archive store: `archive/index.json` and `archive/editions/<key>.json` (TRD §4.7, §10).

Written by the Publisher. Each file is its own store file (validate-then-swap, `.lkg`). An
edition file must name the key it is stored under and be at most `edition_max_bytes`
(`stores.yaml`). Editions are kept 7 days by `release_at` (`retention_days`, FR-CON-04).
"""

import logging
from datetime import datetime
from pathlib import Path

from pipeline.schemas import ArchiveIndex, Edition
from pipeline.stores.errors import StoreCorrupt
from pipeline.stores.files import SnapshotSource, StoreFile, retention_cutoff, stored_keys

log = logging.getLogger(__name__)

INDEX_FILE = "archive/index.json"
EDITIONS_DIR = "archive/editions"


class ArchiveStore:
    def __init__(
        self,
        data_dir: Path,
        *,
        retention_days: int,
        edition_max_bytes: int,
        snapshot: SnapshotSource | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.retention_days = retention_days
        self.edition_max_bytes = edition_max_bytes
        self.snapshot = snapshot
        self.index = StoreFile(data_dir, INDEX_FILE, ArchiveIndex, snapshot=snapshot)

    def edition(self, key: str) -> StoreFile[Edition]:
        """The store file for one edition, `archive/editions/<key>.json`."""
        max_bytes = self.edition_max_bytes

        def check(edition: Edition, size: int) -> None:
            if edition.key != key:
                raise ValueError(f"edition key {edition.key!r} does not match its file {key!r}")
            if size > max_bytes:
                raise ValueError(
                    f"edition is {size} bytes; at most {max_bytes} are allowed "
                    "(stores.yaml edition_max_bytes)"
                )

        rel = f"{EDITIONS_DIR}/{key}.json"
        return StoreFile(self.data_dir, rel, Edition, check=check, snapshot=self.snapshot)

    def read_index(self) -> ArchiveIndex:
        return self.index.read()

    def write_index(self, index: ArchiveIndex) -> None:
        self.index.write(index)

    def read_edition(self, key: str) -> Edition:
        return self.edition(key).read()

    def write_edition(self, edition: Edition) -> None:
        self.edition(edition.key).write(edition)

    def prune(self, now: datetime) -> int:
        """Remove editions released more than `retention_days` ago; return how many.

        The index is rewritten first, so it never lists a deleted file. Edition files the
        index doesn't list (left by an interrupted publish) are removed by their own
        `release_at`.
        """
        cutoff = retention_cutoff(now, self.retention_days)
        index = self.read_index()
        kept = [entry for entry in index.editions if entry.release_at >= cutoff]
        gone = [entry.key for entry in index.editions if entry.release_at < cutoff]
        if gone:
            self.write_index(ArchiveIndex(schema_version=index.schema_version, editions=kept))
        listed = {entry.key for entry in kept}
        for key in stored_keys(self.data_dir / EDITIONS_DIR):
            if key in listed or key in gone:
                continue
            try:
                orphan = self.read_edition(key)
            except StoreCorrupt as exc:
                log.warning(
                    "%s: unlisted edition left in place, unreadable: %s",
                    key,
                    exc,
                    extra={"block": "stores", "event": "prune_skipped", "data": {"key": key}},
                )
                continue
            if orphan.release_at < cutoff:
                gone.append(key)
        for key in gone:
            self.edition(key).delete()
        return len(gone)
