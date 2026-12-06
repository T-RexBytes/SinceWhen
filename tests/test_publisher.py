"""The Publisher, first live version (T-M1-19, FR-PUB-01, FR-CON-04): staging, index order,
7-day pruning and the deploy folder layout. Offline: a temporary copy of the empty stores."""

import json
import shutil
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from pipeline.clock import edition_key
from pipeline.config import load_config
from pipeline.errors import ValidationError
from pipeline.publisher import build_deploy_folder, publish
from pipeline.schemas import Edition
from pipeline.stores import Stores

ROOT = Path(__file__).resolve().parent.parent
CONFIG = load_config()
RAW = json.loads((ROOT / "fixtures" / "editions" / "2026-12-04-daily.json").read_text("utf-8"))
KIND = RAW["kind"]


def edition_on(day: date, *, printed: int | None = None) -> Edition:
    """The fixture edition moved to `day`, released at 8:00 IST."""
    raw = {**RAW, "key": edition_key(day), "date": day.isoformat()}
    raw["release_at"] = f"{day}T08:00:00+05:30"
    edition = Edition.model_validate_json(json.dumps(raw))
    if printed is not None:
        stats = edition.stats.model_copy(update={"printed": printed})
        edition = edition.model_copy(update={"stats": stats})
    return edition


def release(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 2, 30, tzinfo=UTC)  # 8:00 IST


@pytest.fixture
def stores(tmp_path: Path) -> Stores:
    shutil.copytree(ROOT / "fixtures" / "stores" / "empty", tmp_path / "data")
    return Stores.open(tmp_path / "data", CONFIG)


@pytest.fixture
def site(tmp_path: Path) -> Path:
    folder = tmp_path / "site-dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<!doctype html><title>Since When</title>")
    (folder / "assets" / "app.js").write_text("// bundle")
    return folder


def test_publish_writes_the_edition_the_index_and_the_status(stores: Stores) -> None:
    day = date(2026, 12, 7)
    edition = edition_on(day)
    result = publish(stores, edition, now=release(day) - timedelta(hours=1))
    assert result.index_keys == (edition.key,)
    assert stores.archive.read_edition(edition.key) == edition
    entry = stores.archive.read_index().editions[0]
    assert (entry.key, entry.kind, entry.path) == (
        edition.key,
        KIND,
        f"editions/{edition.key}.json",
    )
    assert entry.printed == edition.stats.printed
    assert entry.release_at == edition.release_at
    status = stores.status.read()
    assert status.state == "live"
    assert status.edition_expected is None
    assert status.message is None


def test_the_index_is_newest_first_whatever_the_order_of_publishing(stores: Stores) -> None:
    days = [date(2026, 12, 7), date(2026, 12, 3), date(2026, 12, 4)]
    for day in days:
        publish(stores, edition_on(day), now=release(date(2026, 12, 7)))
    keys = [e.key for e in stores.archive.read_index().editions]
    assert keys == [
        edition_key(d) for d in (date(2026, 12, 7), date(2026, 12, 4), date(2026, 12, 3))
    ]


def test_publishing_a_key_again_replaces_its_entry(stores: Stores) -> None:
    day = date(2026, 12, 7)
    publish(stores, edition_on(day, printed=2), now=release(day))
    publish(stores, edition_on(day, printed=5), now=release(day))
    entries = stores.archive.read_index().editions
    assert [(e.key, e.printed) for e in entries] == [(edition_key(day), 5)]


def test_editions_more_than_seven_days_old_leave_the_index_and_the_disk(stores: Stores) -> None:
    old, edge, today = date(2026, 11, 28), date(2026, 11, 30), date(2026, 12, 7)
    publish(stores, edition_on(old), now=release(old))
    publish(stores, edition_on(edge), now=release(edge))
    result = publish(stores, edition_on(today), now=release(today))
    # 29 Nov is 8 days old and goes; 30 Nov is exactly 7 days old and stays (TRD §10.3).
    assert result.index_keys == (edition_key(today), edition_key(edge))
    assert result.pruned == 1
    assert not stores.archive.edition(edition_key(old)).exists()
    assert stores.archive.edition(edition_key(edge)).exists()


def test_an_edition_with_nothing_printed_is_never_published(stores: Stores) -> None:
    before = stores.archive.index.path.read_bytes()
    with pytest.raises(ValidationError, match="nothing printed"):
        publish(stores, edition_on(date(2026, 12, 7), printed=0), now=release(date(2026, 12, 7)))
    assert stores.archive.index.path.read_bytes() == before
    assert not stores.archive.edition(edition_key(date(2026, 12, 7))).exists()


def test_the_deploy_folder_is_the_site_plus_relative_data(
    stores: Stores, site: Path, tmp_path: Path
) -> None:
    for day in (date(2026, 12, 4), date(2026, 12, 7)):
        publish(stores, edition_on(day), now=release(day))
    out = tmp_path / "deploy"
    out.mkdir()
    (out / "stale.txt").write_text("left over from an earlier run")
    keys = build_deploy_folder(stores, site, out)
    assert keys == [edition_key(date(2026, 12, 7)), edition_key(date(2026, 12, 4))]
    placed = sorted(
        str(p.relative_to(out)).replace("\\", "/") for p in out.rglob("*") if p.is_file()
    )
    assert placed == [
        "assets/app.js",
        *(f"data/editions/{k}.json" for k in sorted(keys)),
        "data/index.json",
        "data/status.json",
        "index.html",
    ]
    index = json.loads((out / "data" / "index.json").read_text("utf-8"))
    for entry in index["editions"]:
        assert (out / "data" / entry["path"]).is_file()  # the paths the site follows are relative
    assert json.loads((out / "data" / "status.json").read_text("utf-8"))["state"] == "live"


def test_the_deploy_folder_needs_a_built_site(stores: Stores, tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="build the site first"):
        build_deploy_folder(stores, tmp_path / "missing", tmp_path / "deploy")


def test_the_deploy_folder_refuses_an_index_that_names_a_missing_edition(
    stores: Stores, site: Path, tmp_path: Path
) -> None:
    day = date(2026, 12, 7)
    publish(stores, edition_on(day), now=release(day))
    stores.archive.edition(edition_key(day)).delete()
    with pytest.raises(ValidationError, match="missing or invalid"):
        build_deploy_folder(stores, site, tmp_path / "deploy")
