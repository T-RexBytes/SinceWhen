"""A4's `extract_facts` extractor: the `FactExtractor` seam backed by `ctx.ai` (T-M2-07).

`AiFactExtractor(ctx)` turns an `ExtractionRequest` into the `extract_facts` job's input
(`pipeline/ai/jobs.py`, PROMPTS.md §3), runs it through `ctx.ai` and returns the validated output
as `ProposedFact`s. It decides nothing: A4 truncates what it returns, matches every quote back to
the text of the source it names (FR-BAR-07) and labels with rules, so a fact the sources do not
contain is discarded and the Print/Forming decision never sees any of it (FR-BAR-08).

- **Untrusted text.** Article text and every other value go through the job's `values` function
  (`extract_facts_values`), which wraps each source with `wrap_source_attrs`: attributes are
  HTML-escaped and a literal `<source` or `</source` in the text is neutralised, so a page cannot
  close its tag or add instructions of its own (SEC-09). The event hint is flattened and
  neutralised the same way.
- **Size.** Each source is cut to its share of `budget.yaml` `paragraph_token_budget` (about four
  characters a token), at a paragraph boundary where there is one. Ranking and de-duplicating
  paragraphs is T-M2-15; until then a source's leading paragraphs are sent. Match-back still
  reads the whole page.
- **Failure.** A4 treats `ProviderError` and `QuotaExhausted` as no facts for this story.
  The router gets the step deadline. If it declines a call that would require waiting past
  that deadline, A4 can still use the time left for evidence checks.
- **No AI.** A4 never calls an extractor when `ctx.no_ai` is set; this class also refuses to run
  then, so it cannot be reached by mistake.

The orchestrator passes `extractor=AiFactExtractor(ctx)` to `a4_verifier.run` when AI is on.
"""

from collections.abc import Sequence

from pipeline.agents.a4_verifier import (
    ExtractionRequest,
    ExtractionSource,
    ProposedFact,
    ProposedQuote,
)
from pipeline.ai.jobs import ExtractFacts, extract_facts_values
from pipeline.context import RunContext
from pipeline.errors import DeadlineReached, ProviderError

__all__ = ["AiFactExtractor"]

JOB = "extract_facts"
_CHARS_PER_TOKEN = 4


def _clip(text: str, limit: int) -> str:
    """At most `limit` characters of `text`: whole leading paragraphs, else a cut at a space."""
    if len(text) <= limit:
        return text
    kept: list[str] = []
    used = 0
    for paragraph in text.split("\n"):
        if used + len(paragraph) + 1 > limit:
            break
        kept.append(paragraph)
        used += len(paragraph) + 1
    if kept:
        return "\n".join(kept)
    cut = text[:limit]
    space = cut.rfind(" ")
    return cut[:space] if space > 0 else cut


class AiFactExtractor:
    """`FactExtractor` over `ctx.ai` (module doc)."""

    def __init__(self, ctx: RunContext) -> None:
        self._ctx = ctx

    def _evidence(self, sources: Sequence[ExtractionSource]) -> list[dict[str, str]]:
        budget = self._ctx.config.budget.paragraph_token_budget * _CHARS_PER_TOKEN
        share = max(budget // max(len(sources), 1), 1)
        return [
            {
                "item_id": s.item_id,
                "outlet": s.outlet,
                "published_at": s.published_at.isoformat(),
                "relevant_paragraphs": _clip(s.text, share),
            }
            for s in sources
        ]

    def extract(self, request: ExtractionRequest) -> list[ProposedFact]:
        if self._ctx.no_ai:
            raise RuntimeError("extract_facts must not run when ctx.no_ai is set")
        values = extract_facts_values(
            event=request.event,
            max_facts_per_story=request.max_facts,
            evidence=self._evidence(request.sources),
        )
        try:
            outcome = self._ctx.ai.run(JOB, values, deadline=self._ctx.step_deadline)
        except DeadlineReached:
            self._ctx.check_deadline()
            raise ProviderError("no extraction attempt fits before the step deadline") from None
        output = outcome.output
        if not isinstance(output, ExtractFacts):
            raise TypeError(f"{JOB} returned {type(output).__name__}")
        return [
            ProposedFact(
                text=fact.text,
                entities=tuple(fact.entities),
                number=None if fact.number is None else fact.number.raw,
                attributed_to=fact.attributed_to,
                stated_by=tuple(ProposedQuote(s.source_id, s.quote) for s in fact.stated_by),
                unit_hint="" if fact.number is None else fact.number.unit_hint,
            )
            for fact in output.facts
        ]
