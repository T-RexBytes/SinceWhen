"""Exercise backup and restore with a disposable local bare remote and fake gh."""

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from pipeline.backup import backup_data
from pipeline.clock import FrozenClock
from pipeline.restore_snapshot import SnapshotError, restore_data

NOW = FrozenClock(datetime(2026, 12, 6, 4, 15, tzinfo=UTC))
TAG = "snapshot-2026-12-06"
FAKE_GH = """
import os
import shutil
import subprocess
import sys
from pathlib import Path

releases = Path(os.environ['FAKE_RELEASES'])
args = sys.argv[1:]
if args[0] == 'api':
    print('\\n'.join(p.name for p in releases.iterdir()))
elif args[:2] == ['release', 'create']:
    release = releases / args[2]
    assert '--prerelease' in args
    release.mkdir()
    shutil.copyfile(args[3], release / 'data.tar.gz')
elif args[:2] == ['release', 'download']:
    out = Path(args[args.index('--output') + 1])
    if os.getenv('FAKE_BAD_ASSET'):
        shutil.copyfile(os.environ['FAKE_BAD_ASSET'], out)
    else:
        shutil.copyfile(releases / args[2] / 'data.tar.gz', out)
    if os.getenv('FAKE_ADVANCE_TO'):
        subprocess.run(['git', '-C', os.environ['FAKE_REMOTE'], 'update-ref',
                        'refs/heads/data', os.environ['FAKE_ADVANCE_TO']], check=True)
elif args[:2] == ['release', 'delete']:
    assert '--cleanup-tag' in args
    shutil.rmtree(releases / args[2])
else:
    raise RuntimeError('Unexpected gh operation')
"""


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path, list[str]]:
    remote, work, releases = (tmp_path / name for name in ("remote", "work", "releases"))
    for path in (remote, work, releases):
        path.mkdir()
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Snapshot test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "snapshot@example.invalid")
    git(remote, "init", "--bare")
    git(work, "init")
    (work / "archive").mkdir()
    (work / "archive" / "a.json").write_bytes(b'{"first":true}\n')
    (work / ".hidden").write_bytes(b"\x00\xff\n")
    git(work, "add", ".")
    git(work, "update-index", "--chmod=+x", ".hidden")
    git(work, "commit", "-m", "first")
    (work / "archive" / "a.json").write_bytes(b'{"second":true}\n')
    git(work, "add", "archive/a.json")
    git(work, "commit", "-m", "second")
    git(work, "remote", "add", "origin", str(remote))
    git(work, "push", "origin", "HEAD:refs/heads/data")
    fake = tmp_path / "fake_gh.py"
    fake.write_text(FAKE_GH, encoding="utf-8")
    monkeypatch.setenv("FAKE_RELEASES", str(releases))
    monkeypatch.setenv("FAKE_REMOTE", str(remote))
    return work, remote, releases, [sys.executable, str(fake)]


def test_snapshot_prunes_squashes_and_restores_tree(
    repo: tuple[Path, Path, Path, list[str]],
) -> None:
    work, remote, releases, gh = repo
    for month in (7, 8, 9, 10, 11):
        (releases / f"snapshot-2026-{month:02d}-01").mkdir()
    (releases / "product-release").mkdir()
    tree = git(work, "rev-parse", "HEAD^{tree}")
    backup_data(work, NOW, dry_run=False, gh=gh)
    assert {p.name for p in releases.iterdir()} == {
        "product-release",
        "snapshot-2026-09-01",
        "snapshot-2026-10-01",
        "snapshot-2026-11-01",
        TAG,
    }
    assert git(remote, "rev-parse", "data^{tree}") == tree
    assert git(remote, "rev-list", "--count", "data") == "1"
    # A concurrent edit (here made after the backup) adds a file the restore should remove.
    (work / "extra.json").write_text("{}", encoding="utf-8")
    git(work, "add", "extra.json")
    git(work, "commit", "-m", "edit")
    git(remote, "fetch", str(work), "HEAD")
    git(remote, "update-ref", "refs/heads/data", "FETCH_HEAD")
    restore_data(work, releases / TAG / "data.tar.gz", tree)
    assert git(remote, "rev-parse", "data^{tree}") == tree
    assert git(remote, "rev-parse", "data^1") == git(work, "rev-parse", "HEAD")


def test_backup_dry_run_never_uses_gh_or_updates_data(
    repo: tuple[Path, Path, Path, list[str]],
) -> None:
    work, remote, releases, _ = repo
    before = git(remote, "rev-parse", "data")
    backup_data(work, NOW, dry_run=True, gh=["no-such-gh"])
    assert not list(releases.iterdir())
    assert git(remote, "rev-parse", "data") == before


def test_unverified_backup_cannot_prune_or_squash(
    repo: tuple[Path, Path, Path, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    work, remote, releases, gh = repo
    for month in (8, 9, 10, 11):
        (releases / f"snapshot-2026-{month:02d}-01").mkdir()
    old_asset = releases.parent / "wrong.tar.gz"
    git(work, "archive", "--format=tar.gz", "-o", str(old_asset), "HEAD^")
    monkeypatch.setenv("FAKE_BAD_ASSET", str(old_asset))
    before = git(remote, "rev-parse", "data")
    with pytest.raises(SnapshotError, match="downloaded snapshot tree"):
        backup_data(work, NOW, dry_run=False, gh=gh)
    assert len(list(releases.iterdir())) == 5
    assert git(remote, "rev-parse", "data") == before


def test_backup_lease_preserves_an_advanced_data_branch(
    repo: tuple[Path, Path, Path, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    work, remote, _releases, gh = repo
    advanced = git(work, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "concurrent write")
    git(remote, "fetch", str(work), advanced)
    monkeypatch.setenv("FAKE_ADVANCE_TO", advanced)
    with pytest.raises(SnapshotError, match=r"push.*lease"):
        backup_data(work, NOW, dry_run=False, gh=gh)
    assert git(remote, "rev-parse", "data") == advanced
