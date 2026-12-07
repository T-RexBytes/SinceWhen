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
            coverage=13,
            soft_news_penalty=17,
        ),
        recency_hours=15,
        coverage_cap=5,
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
        coverage=9,
        soft_news=update,
    )
    assert result == pytest.approx(
        2 * 2 + 3 * 4 + 5 * exp(-0.5) + 7 * update + 11 * 3 + 13 * 5 - 17 * update
    )


def test_soft_penalty_preserves_nonnegative_rank_score() -> None:
    config = Scoring(
        weights=ScoringWeights(
            independent_count=1,
            places_found=1,
            recency=1,
            update_of_important=1,
            confirmed_facts=1,
            coverage=1,
            soft_news_penalty=10,
        ),
        recency_hours=24,
        coverage_cap=8,
    )
    first_seen = datetime(2026, 12, 3, tzinfo=UTC)
    assert (
        score(
            config,
            independent_count=1,
            places_found=1,
            first_seen=first_seen,
            now=first_seen,
            update_of_important=False,
            confirmed_facts=0,
            coverage=1,
            soft_news=True,
        )
        == 0
    )
