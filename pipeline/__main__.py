"""CLI entry: `python -m pipeline <command>` (TRD §2, §15.2).

Commands (build, publish, watchdog, steward, replay, record) are added by the
tasks that implement them; see docs/TASKS.md.
"""

import argparse
import sys
from collections.abc import Sequence

from pipeline.steward import steward


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pipeline",
        description="Since When pipeline: builds, checks and publishes each edition.",
    )
    commands = parser.add_subparsers(dest="command")
    steward.add_parser(commands)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "steward":
        return steward.run_cli(args)
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
