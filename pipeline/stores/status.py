"""Status store `status.json` (TRD §4.7, §10): live, or the expected edition is delayed.

Written by the Publisher and the Watchdog; holds the current state only (no retention).
"""

from pathlib import Path

from pipeline.schemas import Status
from pipeline.stores.files import SnapshotSource, StoreFile

STATUS_FILE = "status.json"


class StatusStore(StoreFile[Status]):
    def __init__(self, data_dir: Path, *, snapshot: SnapshotSource | None = None) -> None:
        super().__init__(data_dir, STATUS_FILE, Status, snapshot=snapshot)
