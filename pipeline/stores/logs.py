"""Run Log store `logs/<key>.json` (TRD §4.7, §10, §13).

One file per edition, written through the Orchestrator. A log must name the edition it is
stored under. Logs are kept 7 days by `started_at` (`retention_days`, FR-CON-04).
"""

import logging
from datetime import datetime
from pathlib import Path

from pipeline.schemas import RunLog
from pipeline.stores.errors import StoreCorrupt
from pipeline.stores.files import SnapshotSource, StoreFile, retention_cutoff, stored_keys

log = logging.getLogger(__name__)

LOGS_DIR = "logs"


class LogStore:
    def __init__(
        self, data_dir: Path, *, retention_days: int, snapshot: SnapshotSource | None = None
    ) -> None:
        self.data_dir = data_dir
        self.retention_days = retention_days
        self.snapshot = snapshot

    def file(self, key: str) -> StoreFile[RunLog]:
        """The store file for one edition's log, `logs/<key>.json`."""

        def check(run_log: RunLog, size: int) -> None:
            if run_log.edition != key:
                raise ValueError(f"log edition {run_log.edition!r} does not match its file {key!r}")

        rel = f"{LOGS_DIR}/{key}.json"
        return StoreFile(self.data_dir, rel, RunLog, check=check, snapshot=self.snapshot)

    def exists(self, key: str) -> bool:
        return self.file(key).exists()

    def read(self, key: str) -> RunLog:
        return self.file(key).read()

    def write(self, run_log: RunLog) -> None:
        self.file(run_log.edition).write(run_log)

    def prune(self, now: datetime) -> int:
        """Remove logs of runs started more than `retention_days` ago; return how many."""
        cutoff = retention_cutoff(now, self.retention_days)
        removed = 0
        for key in stored_keys(self.data_dir / LOGS_DIR):
            try:
                run_log = self.read(key)
            except StoreCorrupt as exc:
                log.warning(
                    "%s: log left in place, unreadable: %s",
                    key,
                    exc,
                    extra={"block": "stores", "event": "prune_skipped", "data": {"key": key}},
                )
                continue
            if run_log.started_at < cutoff:
                self.file(key).delete()
                removed += 1
        return removed
