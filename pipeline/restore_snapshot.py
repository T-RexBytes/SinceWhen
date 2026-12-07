"""Restore a verified data.tar.gz as a new commit on the data branch."""

import argparse
import os
import re
import subprocess
import sys
import tarfile
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory

DATA_REF = "refs/heads/data"


class SnapshotError(RuntimeError):
    """The snapshot could not be verified, created or restored."""


def command(
    argv: Sequence[str], *, data: bytes | None = None, env: dict[str, str] | None = None
) -> bytes:
    try:
        result = subprocess.run(argv, input=data, capture_output=True, env=env, check=True)
    except (OSError, subprocess.CalledProcessError):
        # Command output can include credentials in URLs, so report the operation only.
        name = " ".join(argv[3:4] if argv[0] == "git" else argv[1:3])
        reason = " (data lease or push permission rejected)" if name == "push" else ""
        raise SnapshotError(f"{name} failed{reason}") from None
    return result.stdout


def git(repo: Path, *args: str, data: bytes | None = None, index: Path | None = None) -> bytes:
    env = None if index is None else {**os.environ, "GIT_INDEX_FILE": str(index)}
    return command(["git", "-C", str(repo), *args], data=data, env=env)


def archive_tree(repo: Path, archive: Path) -> str:
    """Recreate the Git tree in a temporary index without extracting files to disk."""
    entries: dict[str, bytes] = {}
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar:
                name = member.name
                if "\\" in name or any(part in ("", ".", "..") for part in name.split("/")):
                    raise SnapshotError("unsafe path in snapshot")
                if member.isdir():
                    continue
                if name in entries:
                    raise SnapshotError("duplicate file in snapshot")
                if member.issym():
                    mode, content = "120000", os.fsencode(member.linkname)
                elif member.isfile():
                    mode = "100755" if member.mode & 0o111 else "100644"
                    handle = tar.extractfile(member)
                    if handle is None:
                        raise SnapshotError("unreadable file in snapshot")
                    with handle:
                        content = handle.read()
                else:
                    raise SnapshotError("unsupported file type in snapshot")
                blob = git(repo, "hash-object", "-w", "--stdin", data=content).strip()
                entries[name] = mode.encode() + b" " + blob + b"\t" + os.fsencode(name) + b"\0"
    except (OSError, EOFError, tarfile.TarError):
        raise SnapshotError("unable to read data.tar.gz") from None

    with TemporaryDirectory() as tmp:
        index = Path(tmp) / "index"
        git(
            repo, "update-index", "-z", "--index-info", data=b"".join(entries.values()), index=index
        )
        return git(repo, "write-tree", index=index).decode().strip()


def push_data(repo: Path, previous: str, commit: str) -> None:
    git(repo, "push", f"--force-with-lease={DATA_REF}:{previous}", "origin", f"{commit}:{DATA_REF}")


def restore_data(repo: Path, archive: Path, expected_tree: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", expected_tree):
        raise SnapshotError("expected a 40-character tree ID from the release notes")
    tree = archive_tree(repo, archive)
    if tree != expected_tree:
        raise SnapshotError("snapshot tree does not match the release notes")
    git(repo, "fetch", "--no-tags", "origin", DATA_REF)
    previous = git(repo, "rev-parse", "FETCH_HEAD").decode().strip()
    commit = git(repo, "commit-tree", tree, "-p", previous, "-m", "Restore data snapshot")
    push_data(repo, previous, commit.decode().strip())
    return f"Restored data tree {tree} in a new commit"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="downloaded data.tar.gz")
    parser.add_argument("expected_tree", help="tree ID from the release notes")
    parser.add_argument(
        "--repo", type=Path, default=Path.cwd(), help="clone with the origin remote"
    )
    args = parser.parse_args()
    try:
        print(restore_data(args.repo, args.archive, args.expected_tree))
    except SnapshotError as exc:
        print(f"Restore: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
