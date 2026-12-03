"""CLI entry: `python -m pipeline <command>` (TRD §2, §15.2).

Commands (build, publish, watchdog, steward, replay, record) are added by the
tasks that implement them; see docs/TASKS.md.
"""

import argparse
import sys
from collections.abc import Sequence


def build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="python -m pipeline",
        description="Since When pipeline: builds, checks and publishes each edition.",
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
