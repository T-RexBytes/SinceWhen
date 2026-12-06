"""Publisher: archive, index, status and the deploy folder (docs/blocks/publisher.md).

First live version (2026-12-06): `publish()` stages one releasable edition through the store layer
(edition file, index newest first with the 7-day pruning, `status.json`) and `build_deploy_folder()`
puts the built site and the public data side by side. Deploying to the hosts is done by
`.github/workflows/build.yml`, never from here, so this module needs no secret and no network.

Only data the site shows goes into the deploy folder: the index, the status and the editions the
index lists. Article text never reaches a store: an edition holds only what a reader sees.
"""

import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final

from pipeline.clock import to_utc
from pipeline.errors import StoreCorrupt, ValidationError
from pipeline.schemas import ArchiveEntry, ArchiveIndex, Edition, Status
from pipeline.stores import Stores

__all__ = ["PublishResult", "build_deploy_folder", "publish"]

SCHEMA_VERSION: Final = 1


@dataclass(frozen=True)
class PublishResult:
    """What staging one edition did."""

    key: str
    index_keys: tuple[str, ...]  # newest first, after pruning
    pruned: int


def _read_index(stores: Stores) -> ArchiveIndex:
    """The current index; a missing or unrecoverable one counts as empty (a first run)."""
    try:
        return stores.archive.read_index()
    except StoreCorrupt:
        return ArchiveIndex(schema_version=SCHEMA_VERSION, editions=[])


def publish(stores: Stores, edition: Edition, *, now: datetime) -> PublishResult:
    """Stage `edition`: edition file, then index, then status.

    Raises `ValidationError` when a file fails its check; the index is then still the earlier
    one. The edition file is written before the index, so the index never names a file that is
    not there. Editions more than the retention days past their `release_at` leave the index and
    the disk, and the index stays newest first with one entry per key.
    """
    now = to_utc(now)
    if edition.stats.printed < 1:
        raise ValidationError("an edition with nothing printed is never published")
    stores.archive.write_edition(edition)
    entry = ArchiveEntry(
        key=edition.key,
        kind=edition.kind,
        release_at=edition.release_at,
        path=f"editions/{edition.key}.json",
        printed=edition.stats.printed,
    )
    kept = [e for e in _read_index(stores).editions if e.key != entry.key]
    entries = sorted([entry, *kept], key=lambda e: e.release_at, reverse=True)
    stores.archive.write_index(ArchiveIndex(schema_version=SCHEMA_VERSION, editions=entries))
    pruned = stores.archive.prune(now)
    stores.status.write(
        Status(
            schema_version=SCHEMA_VERSION,
            state="live",
            edition_expected=None,
            message=None,
            updated_at=now,
        )
    )
    index = stores.archive.read_index()
    return PublishResult(edition.key, tuple(e.key for e in index.editions), pruned)


def build_deploy_folder(stores: Stores, site_dir: Path, out_dir: Path) -> list[str]:
    """`out_dir` = the built site plus `data/` (index, status, the editions the index lists).

    Paths are relative, as the site expects (`data/index.json`, `data/editions/<key>.json`).
    Anything already in `out_dir` is removed first. Returns the edition keys placed, newest
    first. Raises `ValidationError` if the site has not been built or a listed edition is missing
    or invalid.
    """
    if not (site_dir / "index.html").is_file():
        raise ValidationError(f"{site_dir} has no index.html: build the site first (npm run build)")
    # Strict reads: a hand-edited file that is not valid is refused, never replaced by an older
    # copy (`.lkg`) that may still hold a story or edition that was taken down.
    try:
        index = stores.archive.index.read_strict()
    except StoreCorrupt as exc:
        raise ValidationError(f"archive/index.json is not valid: {exc}") from None
    bad: list[str] = []
    for entry in index.editions:
        try:
            stores.archive.edition(entry.key).read_strict()
        except StoreCorrupt:
            bad.append(entry.key)
    if bad:
        raise ValidationError(f"the index lists editions that are missing or invalid: {bad}")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    shutil.copytree(site_dir, out_dir)
    data = out_dir / "data"
    (data / "editions").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(stores.archive.index.path, data / "index.json")
    shutil.copyfile(stores.status.path, data / "status.json")
    for entry in index.editions:
        shutil.copyfile(stores.archive.edition(entry.key).path, data / entry.path)
    return [e.key for e in index.editions]
