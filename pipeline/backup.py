"""Save and verify a weekly release asset before pruning releases and squashing data."""

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory

from pipeline.clock import Clock, SystemClock, ist_date
from pipeline.restore_snapshot import SnapshotError, archive_tree, command, git, push_data

SNAPSHOT_TAG = re.compile(r"snapshot-\d{4}-\d{2}-\d{2}")
ASSET = "data.tar.gz"
KEEP = 4


def backup_data(
    repo: Path, clock: Clock, *, dry_run: bool = True, gh: Sequence[str] = ("gh",)
) -> str:
    commit = git(repo, "rev-parse", "HEAD").decode().strip()
    tree = git(repo, "rev-parse", f"{commit}^{{tree}}").decode().strip()
    tag = f"snapshot-{ist_date(clock.now())}"
    with TemporaryDirectory() as tmp:
        archive = Path(tmp) / ASSET
        git(
            repo,
            "-c",
            "core.autocrlf=false",
            "archive",
            "--format=tar.gz",
            "-o",
            str(archive),
            commit,
        )
        if archive_tree(repo, archive) != tree:
            raise SnapshotError("local snapshot tree differs from the data commit")
        if dry_run:
            return f"Dry run verified {tag} for data tree {tree}"

        listing = command(
            [*gh, "api", "--paginate", "repos/{owner}/{repo}/releases", "--jq", ".[].tag_name"]
        )
        tags = {name for name in listing.decode().splitlines() if SNAPSHOT_TAG.fullmatch(name)}
        newest = sorted(tags | {tag}, reverse=True)
        if tag not in newest[:KEEP]:
            raise SnapshotError("this snapshot is older than the newest retained backups")
        if tag not in tags:
            # Point the release tag at main so it doesn't keep the retired data history alive.
            command(
                [
                    *gh,
                    "release",
                    "create",
                    tag,
                    str(archive),
                    "--target",
                    "main",
                    "--prerelease",
                    "--title",
                    tag,
                    "--notes",
                    f"Data tree: {tree}",
                ]
            )
        downloaded = Path(tmp) / "downloaded.tar.gz"
        command([*gh, "release", "download", tag, "--pattern", ASSET, "--output", str(downloaded)])
        if archive_tree(repo, downloaded) != tree:
            raise SnapshotError("downloaded snapshot tree differs from the data commit")
        for old in newest[KEEP:]:
            command([*gh, "release", "delete", old, "--yes", "--cleanup-tag"])

    if len(git(repo, "rev-list", "--parents", "-n", "1", commit).split()) > 1:
        squash = git(repo, "commit-tree", tree, "-m", f"Data snapshot {tag}").decode().strip()
        push_data(repo, commit, squash)
    return f"Verified {tag} for data tree {tree} and kept the newest {KEEP} snapshots"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path("data"))
    parser.add_argument("--dry-run", action=argparse.BooleanOptionalAction, default=True)
    args = parser.parse_args()
    try:
        print(backup_data(args.repo, SystemClock(), dry_run=args.dry_run))
    except SnapshotError as exc:
        print(f"Backup: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
