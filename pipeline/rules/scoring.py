"""Story ranking score (TRD §7.7)."""

from datetime import datetime, timedelta
from math import exp

from pipeline.config import Scoring


def score(
    config: Scoring,
    *,
    independent_count: int,
    places_found: int,
    first_seen: datetime,
    now: datetime,
    update_of_important: bool,
    confirmed_facts: int,
    coverage: int,
    soft_news: bool,
) -> float:
    """Apply the configured weights to the story's ranking signals."""
    hours_since_first_seen = (now - first_seen) / timedelta(hours=1)
    recency = exp(-hours_since_first_seen / config.recency_hours)
    weights = config.weights
    weighted_score = (
        weights.independent_count * independent_count
        + weights.places_found * places_found
        + weights.recency * recency
        + weights.update_of_important * update_of_important
        + weights.confirmed_facts * confirmed_facts
        + weights.coverage * min(coverage, config.coverage_cap)
        - weights.soft_news_penalty * soft_news
    )
    return max(0.0, weighted_score)
