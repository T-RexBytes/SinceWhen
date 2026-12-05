"""CLI entry: `python -m pipeline <command>` (TRD §2, §15.2).

Commands (build, publish, watchdog, steward, smoke, replay) are added by the tasks that implement
them; see docs/TASKS.md. `record` (T-M1-05) records live feeds and articles into `fixtures/`.
"""

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from pipeline.clock import SystemClock
from pipeline.config import load_config
from pipeline.fetch import SafeFetcher
from pipeline.log import SECRET_NAMES, Logger, Redactor, secret_values
from pipeline.record import record_sources
from pipeline.smoke import runner as smoke_runner
from pipeline.steward import steward

REPO_ROOT = Path(__file__).resolve().parent.parent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pipeline",
        description="Since When pipeline: builds, checks and publishes each edition.",
    )
    commands = parser.add_subparsers(dest="command")
    record = commands.add_parser(
        "record",
        help="record excerpts of live feeds and articles into fixtures/ (manual use only)",
        description="Record live feeds and a few articles from seed sources as test fixtures "
        "(TRD §15.2). Polite: robots.txt, rate limit and size cap apply.",
    )
    record.add_argument(
        "--sources", nargs="+", required=True, metavar="ID", help="seed source ids (or commas)"
    )
    record.add_argument("--out", type=Path, default=REPO_ROOT / "fixtures", help="fixtures dir")
    record.add_argument(
        "--max-items",
        type=int,
        default=None,
        help="entries kept per feed (at most record.max_items in config/fetch.yaml)",
    )
    record.add_argument("--articles", type=int, default=1, help="article excerpts per feed")
    record.add_argument(
        "--feed-url",
        action="append",
        default=[],
        metavar="ID=URL",
        help="use this feed URL for a source instead of discovering it (repeatable)",
    )
    steward.add_parser(commands)
    smoke_runner.add_parser(commands)
    return parser


def _run_record(args: argparse.Namespace) -> int:
    config = load_config()
    wanted = [i for chunk in args.sources for i in chunk.split(",") if i]
    by_id = {s.id: s for s in config.seed_sources.sources}
    unknown = [i for i in wanted if i not in by_id]
    if unknown:
        print(f"unknown source ids: {', '.join(unknown)}", file=sys.stderr)
        return 2
    feed_urls = dict(item.split("=", 1) for item in args.feed_url if "=" in item)
    limits = config.fetch.record
    if args.max_items is not None:  # a flag can lower the limit, never raise it
        limits = limits.model_copy(
            update={"max_items": max(1, min(args.max_items, limits.max_items))}
        )
    clock = SystemClock()
    redactor = Redactor(secret_values(SECRET_NAMES, os.environ))
    log = Logger(clock, block="record", stream=sys.stderr, redactor=redactor)
    with SafeFetcher(config.fetch, clock=clock, log=log) as fetcher:
        report = record_sources(
            fetcher,
            [by_id[i] for i in wanted],
            args.out,
            now=clock.now(),
            log=log,
            tracking_params=config.fetch.tracking_params,
            feed_urls=feed_urls,
            feed_paths=config.steward.feed_paths,
            articles_per_feed=args.articles,
            limits=limits,
        )
    print(f"recorded {len(report.recorded)} sources, {len(report.files)} files")
    for source_id, reason in report.skipped.items():
        print(f"skipped {source_id}: {reason}", file=sys.stderr)
    return 0 if report.recorded else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "record":
        return _run_record(args)
    if args.command == "steward":
        return steward.run_cli(args)
    if args.command == "smoke":
        return smoke_runner.run_cli(args)
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
