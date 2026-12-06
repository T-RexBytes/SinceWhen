"""Quota Ledger store `quota/ledger.json` (TRD §4.7, §6.5, §10).

Written by the AI layer. Its day and minute windows roll inside the ledger itself
(`pipeline/ai/ledger.py`), so the store has no retention to apply.
"""

from pathlib import Path

from pipeline.schemas import QuotaLedger
from pipeline.stores.files import SnapshotSource, StoreFile

LEDGER_FILE = "quota/ledger.json"


class LedgerStore(StoreFile[QuotaLedger]):
    def __init__(self, data_dir: Path, *, snapshot: SnapshotSource | None = None) -> None:
        super().__init__(
            data_dir, LEDGER_FILE, QuotaLedger, snapshot=snapshot, rebuild=_empty_ledger
        )


def _empty_ledger() -> QuotaLedger:
    return QuotaLedger(schema_version=2, models={})
