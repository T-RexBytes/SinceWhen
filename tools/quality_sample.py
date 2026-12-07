"""Save one real day of news locally and show what the rules do with it.

    uv run python tools/quality_sample.py capture   # reads the live feeds (about 5 minutes)
    uv run python tools/quality_sample.py show      # offline: what printed, what was missed

First time: `uv run python -m pipeline.local_models download`, and a local copy of the stores
with `git worktree add data data` (the folder is git-ignored).
Samples go to .cache/quality (git-ignored). They hold real headlines and article text: never
commit them, and never copy them into tests or docs. Nothing is published, no AI is used.
Load only samples you made yourself: they are Python pickles.
"""

import pickle
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pipeline.orchestrator as o  # noqa: E402

OUT = ROOT / ".cache" / "quality"


def capture() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    site = OUT / "site"
    site.mkdir(exist_ok=True)
    (site / "index.html").write_text("<html></html>", "utf-8")
    kept: dict[str, object] = {}
    gate, group, verify = o.gate, o.group, o.a4_verifier.run

    def save_gate(ctx, items, registry, **kw):
        result = gate(ctx, items, registry, **kw)
        kept.update(items=list(result.items), registry=registry, now=ctx.now())
        return result

    def save_group(*args, **kw):
        kept["grouped"] = group(*args, **kw)
        return kept["grouped"]

    def save_verify(*args, **kw):
        kept["verified"] = list(verify(*args, **kw))
        return kept["verified"]

    o.gate, o.group, o.a4_verifier.run = save_gate, save_group, save_verify
    with (OUT / "log.jsonl").open("w", encoding="utf-8") as log:
        result = o.run_build(
            data_dir=ROOT / "data",
            site_dir=site,
            deploy_dir=OUT / "deploy",
            dry_run=True,
            log_stream=log,
            environ={},
        )
    if "verified" not in kept:
        sys.exit(f"Nothing saved, the build stopped early: {result.error}")
    path = OUT / f"{datetime.now(UTC):%Y-%m-%d-%H%M}.pkl"
    path.write_bytes(pickle.dumps(kept))
    print(result.summary)
    print(f"saved {path}")


def show() -> None:
    path = max(OUT.glob("*.pkl"), default=None)
    if path is None:
        sys.exit("No sample yet: run `capture` first.")
    kept = pickle.loads(path.read_bytes())
    items = {item.id: item for item in kept["items"]}
    sources = {source.id: source for source in kept["registry"].sources}

    def line(item_id: str) -> str:
        item = items[item_id]
        return f"{sources[item.source_id].name}: {item.headline}"

    print(f"{path.name}: {len(items)} reports, {len(kept['verified'])} stories\n\nPASSED THE BAR")
    for story in sorted(kept["verified"], key=lambda s: -s.independent_count):
        if story.bar == "print":
            print(f"  {story.independent_count} places | {line(story.item_ids[0])}")
    print("\nPOSSIBLY ONE EVENT, LEFT APART (most outlets first)")

    def owners(group) -> int:
        evidence = (items[i] for i in group.item_ids if items[i].role == "evidence")
        return len({sources[item.source_id].owner_group for item in evidence})

    for group in sorted(kept["grouped"].grouping.doubtful, key=owners, reverse=True):
        print(f"  {owners(group)} outlets")
        for cluster in group.clusters:
            print(f"     [{len(cluster)}] {line(cluster[0])}")


if __name__ == "__main__":
    if sys.argv[1:] not in (["capture"], ["show"]):
        sys.exit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8")
    capture() if sys.argv[1] == "capture" else show()
