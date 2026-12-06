"""The bar: Print or Forming (FR-BAR-01, FR-BAR-02, FR-BAR-03, FR-BAR-08; a4-verifier.md Part 1).

Bar-critical. Pure functions: no I/O, no clock, no network, no AI. Nothing here takes a fact, an
extraction result, a quality level or any other model output as input, so the decision cannot
depend on them (FR-BAR-03, FR-BAR-08).

For one candidate story's items:

1. `places_found` = distinct owner groups across discovery + evidence items (`independence`);
2. `independent_count` = distinct owner groups across **evidence** items (`independence`);
3. `verified` = `independent_count >= 1`;
4. **Print** if `places_found >= MIN_PLACES_TO_PRINT` (2) **and** `verified`; otherwise
   **Forming**. A story that fails the bar never goes to a section (FR-BAR-02).

Collapsing by owner group, republished copies, wire credits and dropped items are all
`independence.py`'s: this module only counts what it returns and compares.
"""

from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass

from pipeline.rules.independence import CopyEvidence, WireCredit, independent_count, places_found
from pipeline.schemas.item import Item
from pipeline.schemas.story import MIN_PLACES_TO_PRINT, Bar

__all__ = ["BarDecision", "assess_bar", "decide_bar"]


@dataclass(frozen=True, slots=True)
class BarDecision:
    """What the bar decided for one story, with the numbers it decided on."""

    places_found: int
    independent_count: int
    verified: bool
    bar: Bar


def decide_bar(places: int, independent: int) -> BarDecision:
    """The bar for a story found in `places` places, `independent` of them evidence owners.

    Raises `ValueError` for counts no story can have (nothing found, or more evidence owner
    groups than places), so a bug upstream cannot quietly print or hide a story.
    """
    if places < 1:
        raise ValueError(f"a story is found in at least one place, got {places}")
    if independent < 0 or independent > places:
        raise ValueError(
            f"independent_count must be between 0 and places_found ({places}), got {independent}"
        )
    verified = independent >= 1
    bar: Bar = "print" if verified and places >= MIN_PLACES_TO_PRINT else "forming"
    return BarDecision(places, independent, verified, bar)


def assess_bar(
    items: Sequence[Item],
    *,
    wire_credits: Sequence[WireCredit],
    evidence_owners: AbstractSet[str],
    lookup: Mapping[str, Item] | None = None,
    copies: CopyEvidence | None = None,
) -> BarDecision:
    """The bar for one story's `items` (TRD §7.2 counting).

    `evidence_owners` = owner groups of the evidence sources in the registry in use now;
    `lookup` = every item of the edition, so `republished_of` links can be followed; `copies` =
    what the downloaded article pages say about agency copies. It only merges owner groups, so
    it can lower a count and never raise one: a Forming story stays Forming.
    """
    return decide_bar(
        places_found(items, wire_credits=wire_credits, lookup=lookup, copies=copies),
        independent_count(
            items,
            wire_credits=wire_credits,
            evidence_owners=evidence_owners,
            lookup=lookup,
            copies=copies,
        ),
    )
