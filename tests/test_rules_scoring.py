"""TRD §7.7 scoring with distinct weights and a fractional age."""

from datetime import UTC, datetime, timedelta
from math import exp

import pytest

from pipeline.config import Scoring, ScoringWeights
from pipeline.rules.scoring import score


@pytest.mark.parametrize("update", [False, True])
def test_score_uses_all_configured_weights_and_recency(update: bool) -> None:
    config = Scoring(
        weights=ScoringWeights(
            independent_count=2,
            places_found=3,
            recency=5,
            update_of_important=7,
            confirmed_facts=11,
        ),
        recency_hours=15,
    )
    first_seen = datetime(2026, 12, 3, tzinfo=UTC)
    result = score(
        config,
        independent_count=2,
        places_found=4,
        first_seen=first_seen,
        now=first_seen + timedelta(hours=7, minutes=30),
        update_of_important=update,
        confirmed_facts=3,
    )
    assert result == pytest.approx(2 * 2 + 3 * 4 + 5 * exp(-0.5) + 7 * update + 11 * 3)
