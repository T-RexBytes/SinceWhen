"""One store file: validate-then-swap writes, a last-known-good copy, recovery (TRD §10).

Every store is a JSON file on the `data` branch (checked out at `./data`). For a file
`<file>` (for example `registry/sources.json`) the layer also uses, in the same folder:

- `<file>.new`: the candidate a write puts down and re-reads before swapping it in;
- `<file>.lkg`: the last-known-good copy, the previous valid current file.

Write (TRD §10.2, FR-BAK-01): serialise to `.new` → re-read and validate it (schema and size
bounds) → rename current → `.lkg` (only if current is itself valid, so a corrupt file never
replaces the last good copy) → rename `.new` → current. A failed check deletes `.new`, keeps
current and raises `ValidationError`.

Read (TRD §10.4, FR-BAK-04): current valid → use it; otherwise recover from `.lkg`, then the
latest weekly snapshot, then (Story Memory only) a rebuild from the archive. The first valid
copy is written back as current and the recovery is logged as `warn`. If every step fails,
`StoreCorrupt` names each step and why it failed.
"""

import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

import pydantic
from pydantic_core import PydanticSerializationError

from pipeline.errors import StoreCorrupt, ValidationError
from pipeline.schemas import Contract
from pipeline.schemas.common import EDITION_KEY_PATTERN

log = logging.getLogger(__name__)

SnapshotSource = Callable[[str], bytes | None]
"""Fetch a store file from the latest `snapshot-*` release (backups.md), by its path on the
`data` branch (for example `registry/sources.json`); `None` if no snapshot holds it."""

RecoveryStep = Literal["lkg", "snapshot", "rebuild"]


@dataclass(frozen=True)
class Recovery:
    """A store read that needed recovery: which file, the step that worked, and why the
    steps before it failed. Logged as `warn`; the Orchestrator copies it into the Run Log."""

    store: str
    step: RecoveryStep
    problems: tuple[str, ...]


def _check_size(model: Contract, size: int) -> None:
    """Default size bound: none beyond the schema. Stores pass their own (TRD §10.2)."""


class StoreFile[M: Contract]:
    """Validated access to one JSON store file under the data folder."""

    def __init__(
        self,
        data_dir: Path,
        rel: str,
        model: type[M],
        *,
        check: Callable[[M, int], None] = _check_size,
        snapshot: SnapshotSource | None = None,
        rebuild: Callable[[], M] | None = None,
    ) -> None:
        """`check(model, size_in_bytes)` raises `ValueError` when a valid document is out of
        bounds; it runs on every write and on every read. `rebuild` is the last recovery step
        (Story Memory only)."""
        self.rel = rel
        self.model = model
        self.path = data_dir / rel
        self.new_path = self.path.with_name(self.path.name + ".new")
        self.lkg_path = self.path.with_name(self.path.name + ".lkg")
        self._check = check
        self._snapshot = snapshot
        self._rebuild = rebuild
        self.recoveries: list[Recovery] = []

    # ---- Reading ---------------------------------------------------------------------------

    def exists(self) -> bool:
        """True if the current file is present (valid or not)."""
        return self.path.is_file()

    def read(self) -> M:
        """The current document, validated; on failure, recovery runs once (TRD §10.4)."""
        try:
            return self._load(self.path, "current")
        except StoreCorrupt as exc:
            return self._recover([str(exc)])

    def read_strict(self) -> M:
        """The current document, validated, with no recovery: `StoreCorrupt` if it is not valid.

        For a reader that must see exactly what is on disk (a hand edit must never be replaced
        by an older copy that still holds what was removed).
        """
        return self._load(self.path, "current")

    def recover(self) -> M:
        """Walk current → `.lkg` → snapshot → rebuild and return the first valid copy."""
        return self.read()

    def _parse(self, raw: bytes, origin: str) -> M:
        try:
            doc = self.model.model_validate_json(raw)
        except pydantic.ValidationError as exc:
            raise StoreCorrupt(f"{origin}: {_summary(exc)}") from None
        try:
            self._check(doc, len(raw))
        except ValueError as exc:
            raise StoreCorrupt(f"{origin}: {exc}") from None
        return doc

    def _load(self, path: Path, origin: str) -> M:
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            raise StoreCorrupt(f"{origin}: missing") from None
        except OSError as exc:
            raise StoreCorrupt(f"{origin}: cannot read ({exc.strerror})") from None
        return self._parse(raw, origin)

    def _from_snapshot(self) -> M:
        if self._snapshot is None:
            raise StoreCorrupt("snapshot: no snapshot source configured")
        raw = self._snapshot(self.rel)
        if raw is None:
            raise StoreCorrupt("snapshot: not in the latest snapshot")
        return self._parse(raw, "snapshot")

    def _from_rebuild(self) -> M:
        if self._rebuild is None:
            raise StoreCorrupt("rebuild: not available for this store")
        return self._rebuild()

    def _recover(self, problems: list[str]) -> M:
        steps: list[tuple[RecoveryStep, Callable[[], M]]] = [
            ("lkg", lambda: self._load(self.lkg_path, "lkg")),
            ("snapshot", self._from_snapshot),
            ("rebuild", self._from_rebuild),
        ]
        for step, load in steps:
            try:
                doc = load()
                # Restore it as current. Current is invalid, so `.lkg` is left as it is.
                self.write(doc)
            except (StoreCorrupt, ValidationError) as exc:
                problems.append(str(exc))
                continue
            recovery = Recovery(store=self.rel, step=step, problems=tuple(problems))
            self.recoveries.append(recovery)
            log.warning(
                "%s recovered from %s (%s)",
                self.rel,
                step,
                "; ".join(problems),
                extra={
                    "block": "stores",
                    "event": "store_recovered",
                    "data": {"store": self.rel, "step": step, "problems": problems},
                },
            )
            return doc
        raise StoreCorrupt(f"{self.rel}: no valid copy found: " + "; ".join(problems))

    # ---- Writing ---------------------------------------------------------------------------

    def write(self, doc: M) -> None:
        """Validate-then-swap (TRD §10.2). Raises `ValidationError` and keeps current if the
        document fails its schema or size bounds."""
        try:
            raw = doc.model_dump_json(indent=2).encode("utf-8") + b"\n"
        except (PydanticSerializationError, ValueError, TypeError) as exc:
            raise ValidationError(f"{self.rel}: cannot serialise: {exc}") from None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            _write_durably(self.new_path, raw)
            self._parse(self.new_path.read_bytes(), "new copy")
        except StoreCorrupt as exc:
            self.new_path.unlink(missing_ok=True)
            raise ValidationError(f"{self.rel}: write rejected, current kept: {exc}") from None
        except BaseException:
            self.new_path.unlink(missing_ok=True)
            raise
        if self._is_valid(self.path):
            os.replace(self.path, self.lkg_path)
        os.replace(self.new_path, self.path)

    def _is_valid(self, path: Path) -> bool:
        try:
            self._load(path, "current")
        except StoreCorrupt:
            return False
        return True

    def delete(self) -> None:
        """Remove the file with its `.lkg` and any `.new` left by a crash (retention)."""
        for path in (self.path, self.lkg_path, self.new_path):
            path.unlink(missing_ok=True)


def retention_cutoff(now: datetime, retention_days: int) -> datetime:
    """The oldest time a store keeps (TRD §10.3, FR-CON-04).

    Anything strictly older than `now - retention_days` is removed; exactly `retention_days`
    old is kept. `now` is UTC from `pipeline.clock`; `retention_days` from `schedule.yaml`.
    """
    if now.utcoffset() != timedelta(0):
        raise ValueError(f"now must be a UTC datetime (from pipeline.clock), got {now!r}")
    if retention_days <= 0:
        raise ValueError(f"retention_days must be positive, got {retention_days}")
    return now - timedelta(days=retention_days)


_KEYED_NAME = re.compile(rf"({EDITION_KEY_PATTERN})\.json(?:\.lkg)?")


def stored_keys(folder: Path) -> list[str]:
    """Edition keys with a file (current or `.lkg`) in a per-edition folder, sorted."""
    if not folder.is_dir():
        return []
    keys = {m.group(1) for p in folder.iterdir() if (m := _KEYED_NAME.fullmatch(p.name))}
    return sorted(keys)


def _write_durably(path: Path, raw: bytes) -> None:
    with path.open("wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())


def _summary(exc: pydantic.ValidationError) -> str:
    first = exc.errors(include_url=False, include_input=False)[0]
    where = ".".join(str(part) for part in first["loc"]) or "(top level)"
    more = f" (+{exc.error_count() - 1} more)" if exc.error_count() > 1 else ""
    return f"invalid: {where}: {first['msg']}{more}"
