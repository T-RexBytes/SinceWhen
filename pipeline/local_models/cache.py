"""Per-text result caches for the local models (TRD §1.1, §9.1).

An embedding or an entity list depends only on the model and the text, so each result is
cached under a key made from both: `sha256(identity + text)`. A rerun (a resumed build, a
second edition that sees the same item again) then never recomputes it, and a different model,
revision or setting changes `identity`, so its old results are simply never found.

`DiskCache` keeps one small JSON file per key under a directory (the build workflow restores
that directory between runs). A file that cannot be read or parsed counts as a miss and is
recomputed; a cache problem never fails a build.
"""

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

__all__ = ["CacheStats", "DiskCache", "KeyValueCache", "MemoryCache", "cache_key"]


def cache_key(identity: str, text: str) -> str:
    """The cache key for `text` under the model `identity` (hex SHA-256)."""
    digest = hashlib.sha256()
    digest.update(identity.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(text.encode("utf-8"))
    return digest.hexdigest()


class KeyValueCache(Protocol):
    """A string-to-string store. `get` returns None when the key is absent or unreadable."""

    def get(self, key: str) -> str | None: ...

    def put(self, key: str, value: str) -> None: ...


@dataclass
class CacheStats:
    """How a cached model was used: `hits` came from the cache, `misses` were computed."""

    hits: int = 0
    misses: int = 0


class MemoryCache:
    """An in-process cache (tests, and runs that do not need results to outlive them)."""

    def __init__(self) -> None:
        self._values: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self._values.get(key)

    def put(self, key: str, value: str) -> None:
        self._values[key] = value

    def __len__(self) -> int:
        return len(self._values)


class DiskCache:
    """One file per key under `root`, grouped in two-character folders. Writes are atomic."""

    def __init__(self, root: Path, *, namespace: str) -> None:
        self._root = root / namespace

    def _path(self, key: str) -> Path:
        return self._root / key[:2] / f"{key}.json"

    def get(self, key: str) -> str | None:
        try:
            return self._path(key).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    def put(self, key: str, value: str) -> None:
        path = self._path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(value)
                os.replace(tmp_name, path)
            except BaseException:
                Path(tmp_name).unlink(missing_ok=True)
                raise
        except OSError:
            # A cache that cannot be written only costs a recompute next time.
            return

    def __len__(self) -> int:
        return sum(1 for _ in self._root.glob("*/*.json"))


def encode_json(value: object) -> str:
    """Compact, stable JSON for cache values."""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)
