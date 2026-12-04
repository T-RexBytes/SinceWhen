"""Store recovery at build start (TRD §10.4, FR-BAK-04).

`recover_all()` reads every store once: the registry, Story Memory, the archive index and
every edition it lists, the Quota Ledger and the status. A valid store is used as it is; an
invalid one is recovered (`.lkg` → snapshot → rebuild, see `files.py`) and logged as `warn`.
Stores that cannot be recovered are all reported in one `StoreCorrupt`, so the build fails
at start with the full picture.
"""

from pipeline.schemas import Contract
from pipeline.stores.access import Stores
from pipeline.stores.errors import StoreCorrupt
from pipeline.stores.files import Recovery, StoreFile


def recover_all(stores: Stores) -> list[Recovery]:
    """Read and, where needed, recover every store; return the recoveries made."""
    recoveries: list[Recovery] = []
    failures: list[str] = []
    _read(stores.registry, recoveries, failures)
    _read(stores.memory, recoveries, failures)
    index = _read(stores.archive.index, recoveries, failures)
    for entry in index.editions if index is not None else []:
        _read(stores.archive.edition(entry.key), recoveries, failures)
    _read(stores.ledger, recoveries, failures)
    _read(stores.status, recoveries, failures)
    if failures:
        raise StoreCorrupt("stores could not be recovered:\n" + "\n".join(failures))
    return recoveries


def _read[M: Contract](
    store: StoreFile[M], recoveries: list[Recovery], failures: list[str]
) -> M | None:
    seen = len(store.recoveries)
    try:
        doc = store.read()
    except StoreCorrupt as exc:
        failures.append(str(exc))
        return None
    recoveries.extend(store.recoveries[seen:])
    return doc
