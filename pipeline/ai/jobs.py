"""The eight AI jobs: output models (wire and full form), decoders and prompt inputs (T-M2-05).

PROMPTS.md §1-§8 give each job's FULL form (what the pipeline validates and the rules use);
§0.4 gives the WIRE form (short keys, what the model returns). `build_jobs()[name]` is the router's
`JobSpec`: the loaded prompt, the wire model (sent to the provider as the reply schema), the full
model, the decoder from wire JSON to the full form and the `values` function:

    spec = build_jobs()["extract_facts"]
    run_prompt(provider, model, spec.prompt, spec.values(**inputs),
               wire_schema=spec.wire_schema, full_schema=spec.full_schema, decode=spec.decode)

Importing this module registers each wire model in `prompt_loader.SCHEMAS` under the name the
prompt file's `output_schema` uses. The prompt loader fills only `{{name}}` variables, so each
job also has a `values` function that renders the lists and optional blocks of PROMPTS.md
(`{{#items}}...`) into those variables. Text that comes from outside goes into `<source>` tags
through `wrap_source` / `wrap_source_attrs`, which keep it from closing its tag (SEC-09).
"""

import html
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from pipeline.ai.base import InvalidOutput
from pipeline.ai.output import K, KeyMap, make_decoder
from pipeline.ai.prompt_loader import (
    SCHEMAS,
    escape_source_tags,
    load_prompts,
    wrap_source,
    wrap_source_attrs,
)
from pipeline.ai.router import JobSpec
from pipeline.config import SectionId

__all__ = [
    "KEYMAPS",
    "ExtractFacts",
    "ExtractFactsWire",
    "GateUnsure",
    "GateUnsureWire",
    "GroupConfirm",
    "GroupConfirmWire",
    "JobSpec",
    "JudgeSource",
    "JudgeSourceWire",
    "NewFacts",
    "NewFactsWire",
    "ReviewStory",
    "ReviewStoryWire",
    "SectionTiebreak",
    "SectionTiebreakWire",
    "WriteStory",
    "WriteStoryWire",
    "build_jobs",
    "check_ids_exactly_once",
    "encode_wire",
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


Id = Annotated[str, Field(min_length=1)]

# ---- 1. gate_unsure -----------------------------------------------------------------------

GateType = Literal[
    "news", "opinion", "analysis", "clickbait", "entertainment", "sponsored", "other"
]


class GateItem(_Model):
    id: Id
    type: GateType
    reason: Annotated[str, Field(max_length=120)] | None


class GateUnsure(_Model):
    items: list[GateItem]


class GateItemWire(_Model):
    i: Id
    t: GateType
    y: Annotated[str, Field(max_length=120)] | None = None


class GateUnsureWire(_Model):
    r: list[GateItemWire] = []


# ---- 2. group_confirm ---------------------------------------------------------------------


class Group(_Model):
    item_ids: Annotated[list[Id], Field(min_length=1)]
    event: Annotated[str, Field(min_length=1, max_length=100)]


class GroupConfirm(_Model):
    groups: list[Group]


class GroupWire(_Model):
    i: Annotated[list[Id], Field(min_length=1)]
    e: Annotated[str, Field(min_length=1, max_length=100)]


class GroupConfirmWire(_Model):
    g: list[GroupWire] = []


# ---- 3. extract_facts ---------------------------------------------------------------------

Quote = Annotated[str, Field(min_length=1, max_length=200)]
FactText = Annotated[str, Field(min_length=1, max_length=300)]


class FactNumber(_Model):
    raw: Annotated[str, Field(min_length=1)]
    unit_hint: str


class StatedBy(_Model):
    source_id: Id
    quote: Quote


class Fact(_Model):
    text: FactText
    entities: list[str]
    number: FactNumber | None
    stated_by: Annotated[list[StatedBy], Field(min_length=1)]
    attributed_to: str | None


class ExtractFacts(_Model):
    facts: list[Fact]


class FactNumberWire(_Model):
    r: Annotated[str, Field(min_length=1)]
    u: str = ""


class StatedByWire(_Model):
    i: Id
    q: Quote


class FactWire(_Model):
    t: FactText
    e: list[str] = []
    n: FactNumberWire | None = None
    s: Annotated[list[StatedByWire], Field(min_length=1)]
    a: str | None = None


class ExtractFactsWire(_Model):
    f: list[FactWire] = []


# ---- 4. new_facts -------------------------------------------------------------------------

Summary = Annotated[str, Field(min_length=1, max_length=140)]


class NewFacts(_Model):
    has_new_facts: bool
    new_fact_ids: list[Id]
    summary_of_change: Summary | None


class NewFactsWire(_Model):
    y: bool
    n: list[Id] = []
    c: Summary | None = None


# ---- 5. section_tiebreak ------------------------------------------------------------------


class SectionTiebreak(_Model):
    section: SectionId


class SectionTiebreakWire(_Model):
    s: SectionId


# ---- 6. write_story -----------------------------------------------------------------------

Bullets = Annotated[list[Annotated[str, Field(min_length=1)]], Field(min_length=1, max_length=3)]
Text = Annotated[str, Field(min_length=1)]


class Brief(_Model):
    what: Text
    why: Text | None
    numbers_note: Text | None


class WriteStory(_Model):
    headline: Text
    bullets: Bullets
    brief: Brief


class WriteStoryWire(_Model):
    h: Text
    b: Bullets
    w: Text
    y: Text | None = None
    n: Text | None = None


# ---- 7. review_story ----------------------------------------------------------------------

ReviewField = Literal["headline", "bullets[0]", "bullets[1]", "bullets[2]", "what", "why"]
ReviewType = Literal["claim_as_fact", "hype", "speculation", "misleading", "unsupported", "style"]
Detail = Annotated[str, Field(min_length=1, max_length=160)]


class Problem(_Model):
    field: ReviewField
    type: ReviewType
    detail: Detail


class ReviewStory(_Model):
    # `pass` is a Python keyword: the field is `pass_` with the alias `pass`.
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, populate_by_name=True)

    pass_: bool = Field(alias="pass")
    problems: list[Problem]


class ProblemWire(_Model):
    f: ReviewField
    t: ReviewType
    d: Detail


class ReviewStoryWire(_Model):
    p: bool
    x: list[ProblemWire] = []


# ---- 8. judge_source ----------------------------------------------------------------------

PublicationType = Literal[
    "news_outlet",
    "specialist_press",
    "company_blog",
    "personal_blog",
    "aggregator",
    "content_farm",
    "state_directed",
    "other",
]
Concern = Annotated[str, Field(min_length=1, max_length=120)]


class JudgeSource(_Model):
    publication_type: PublicationType
    mostly_reporting: bool
    owner_named: str | None
    concerns: list[Concern]


class JudgeSourceWire(_Model):
    k: PublicationType
    r: bool
    o: str | None = None
    c: list[Concern] = []


# ---- decoders (wire short key -> full field, PROMPTS.md §0.4) -------------------------------

KEYMAPS: Final[dict[str, KeyMap]] = {
    "gate_unsure": {"r": K("items", sub={"i": "id", "t": "type", "y": "reason"}, fill=[])},
    "group_confirm": {"g": K("groups", sub={"i": "item_ids", "e": "event"}, fill=[])},
    "extract_facts": {
        "f": K(
            "facts",
            sub={
                "t": "text",
                "e": K("entities", fill=[]),
                "n": K("number", sub={"r": "raw", "u": K("unit_hint", fill="")}),
                "s": K("stated_by", sub={"i": "source_id", "q": "quote"}),
                "a": "attributed_to",
            },
            fill=[],
        )
    },
    "new_facts": {
        "y": "has_new_facts",
        "n": K("new_fact_ids", fill=[]),
        "c": "summary_of_change",
    },
    "section_tiebreak": {"s": "section"},
    "write_story": {
        "h": "headline",
        "b": "bullets",
        "w": "brief.what",
        "y": "brief.why",
        "n": "brief.numbers_note",
    },
    "review_story": {
        "p": "pass",
        "x": K("problems", sub={"f": "field", "t": "type", "d": "detail"}, fill=[]),
    },
    "judge_source": {
        "k": "publication_type",
        "r": "mostly_reporting",
        "o": "owner_named",
        "c": K("concerns", fill=[]),
    },
}


def _dig(data: Mapping[str, Any], dotted: str) -> Any:
    for part in dotted.split("."):
        if not isinstance(data, Mapping) or part not in data:
            return None
        data = data[part]
    return data


def _encode_object(full: Mapping[str, Any], keys: KeyMap) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for short, spec in keys.items():
        k = K(spec) if isinstance(spec, str) else spec
        value = _dig(full, k.name)
        if value is None or value == [] or value == k.fill:
            continue  # omitted keys are filled back by the decoder
        if k.sub is not None:
            sub = k.sub
            value = (
                [_encode_object(v, sub) for v in value]
                if isinstance(value, list)
                else _encode_object(value, sub)
            )
        out[short] = value
    return out


def encode_wire(job: str, full: BaseModel) -> dict[str, Any]:
    """The inverse of the job's decoder: a full-form model to its shortest wire form (null and
    empty values left out). Used for round-trip tests and to write recorded replies."""
    return _encode_object(full.model_dump(by_alias=True), KEYMAPS[job])


def check_ids_exactly_once(output_ids: Sequence[str], input_ids: Sequence[str]) -> None:
    """Check decoded IDs for gate_unsure and group_confirm (PROMPTS.md §1 and §2).

    T-M2-06 wires this check into the callers. Raise the repair path's `InvalidOutput` without
    echoing model-supplied IDs.
    """
    wanted = dict.fromkeys(input_ids)
    seen = Counter(output_ids)
    missing = [item_id for item_id in wanted if item_id not in seen]
    repeated = sum(seen[item_id] > 1 for item_id in wanted)
    unknown = len(seen.keys() - wanted.keys())
    if missing or repeated or unknown:
        raise InvalidOutput(
            "ids must each appear exactly once: "
            f"missing {', '.join(missing) or 'none'}; {repeated} repeated; {unknown} unknown"
        )


# ---- prompt inputs (the `{{#...}}` sections of PROMPTS.md, rendered to variables) ------------

Rows = Sequence[Mapping[str, str]]


_esc = escape_source_tags


def _flat(text: str) -> str:
    """For values that go into a system prompt: tags neutralised, whitespace collapsed, so the
    value cannot add lines of its own."""
    return " ".join(_esc(text).split())


def _lines(rows: Rows, template: str) -> str:
    return "\n".join(template.format(**{k: _esc(v) for k, v in row.items()}) for row in rows)


def gate_unsure_values(*, items: Rows) -> dict[str, str]:
    """items: id, outlet, section_label, headline, excerpt."""
    blocks = [
        wrap_source_attrs(
            {"id": r["id"], "outlet": r["outlet"], "section_label": r["section_label"]},
            f"HEADLINE: {r['headline']}\nEXCERPT: {r['excerpt']}",
        )
        for r in items
    ]
    return {"items": "\n".join(blocks)}


def group_confirm_values(*, items: Rows) -> dict[str, str]:
    """items: id, outlet, published_at, headline, excerpt."""
    blocks = [
        wrap_source(
            r["id"],
            r["outlet"],
            r["published_at"],
            f"HEADLINE: {r['headline']}\nEXCERPT: {r['excerpt']}",
        )
        for r in items
    ]
    return {"items": "\n".join(blocks)}


def extract_facts_values(*, event: str, max_facts_per_story: int, evidence: Rows) -> dict[str, str]:
    """evidence: item_id, outlet, published_at, relevant_paragraphs, optional also_in
    (comma-separated item ids that carry the same text)."""
    blocks = []
    for r in evidence:
        attrs = {"id": r["item_id"], "outlet": r["outlet"], "published": r["published_at"]}
        if r.get("also_in"):
            attrs["also_in"] = r["also_in"]
        blocks.append(wrap_source_attrs(attrs, r["relevant_paragraphs"]))
    return {
        "event": _flat(event),
        "max_facts_per_story": str(max_facts_per_story),
        "evidence": "\n".join(blocks),
    }


def new_facts_values(*, headline_previous: str, stored: Rows, today: Rows) -> dict[str, str]:
    """stored, today: id, text."""
    line = "- [{id}] {text}"
    return {
        "headline_previous": _esc(headline_previous),
        "stored": _lines(stored, line),
        "today": _lines(today, line),
    }


def section_tiebreak_values(*, evidence_headlines: str, top_facts: str) -> dict[str, str]:
    """Both go inside a `<source>` block, so a literal source tag is neutralised."""
    return {
        "evidence_headlines": escape_source_tags(evidence_headlines),
        "top_facts": escape_source_tags(top_facts),
    }


def _fact_lines(facts: Rows) -> str:
    out = []
    for f in facts:
        by = f" by {_esc(f['claimed_by'])}" if f.get("claimed_by") else ""
        values = f" (values: {_esc(f['values'])})" if f.get("values") else ""
        out.append(f"- [{_esc(f['label'])}{by}] {_esc(f['text'])}{values}")
    return "\n".join(out)


def _story_sources(evidence: Rows) -> str:
    return "\n".join(
        wrap_source(
            row["item_id"],
            row["outlet"],
            row["published_at"],
            f"HEADLINE: {row['headline']}\n{row['relevant_paragraphs']}",
        )
        for row in evidence
    )


def write_story_values(
    *,
    section: str,
    facts: Rows,
    evidence: Rows,
    short_brief: bool = False,
    few_facts: bool = False,
    bullet_max: int = 3,
    what_words: tuple[int, int] | None = None,
    summary_of_change: str | None = None,
    timeline: Rows = (),
    reviewer_notes: Sequence[str] = (),
) -> dict[str, str]:
    """facts: label (CONFIRMED / CLAIM / FIGURES DIFFER), optional claimed_by, text, and optional
    values: the verified values with their attribution, e.g. "40 billion parameters (Example
    Wire); 45 billion parameters (Example Post)" for FIGURES DIFFER or a CLAIM.
    evidence: item_id, outlet, published_at, headline, relevant_paragraphs.
    `summary_of_change` set means this is an UPDATE (then `timeline`: at, text).
    `reviewer_notes` are the Auditor's problems on a rewrite (PROMPTS.md §7, rule after)."""
    update_note = ""
    update_timeline = ""
    if summary_of_change is not None:
        update_note = (
            "- This is an UPDATE to an earlier story. If FACTS state what CHANGED, lead the "
            "headline and the first bullet with it; otherwise ignore this summary. "
            f"Summary: {_flat(summary_of_change)}"
        )
        update_timeline = "PREVIOUS TIMELINE:\n" + _lines(timeline, "- {at}: {text}") + "\n"
    notes = ""
    if reviewer_notes:
        listed = "\n".join(f"- {_esc(n)}" for n in reviewer_notes)
        notes = f"REVIEWER NOTES (fix these problems):\n{listed}"
    low, high = what_words or ((30, 60) if short_brief else (60, 120))
    what = f"{low}\u2013{high} words."
    if few_facts:
        what += " Use one or two sentences if that covers the facts."
    elif short_brief:
        what = f"(Short brief: {what})"
    bullets = (
        ("1 bullet" if bullet_max == 1 else f"1 to {bullet_max} bullets")
        if few_facts
        else f"{bullet_max} bullets"
    )
    return {
        "section": _esc(section),
        "bullet_target": bullets,
        "short_brief_what": what,
        "short_brief_why": (
            "(Short brief: null.)"
            if short_brief
            else "40\u201390 words. Include only when a FACT explicitly states a reason. "
            "Otherwise null."
        ),
        "update_note": update_note,
        "facts": _fact_lines(facts),
        "update_timeline": update_timeline,
        "evidence": _story_sources(evidence),
        "reviewer_notes": notes,
    }


def review_story_values(
    *,
    facts: Rows,
    headline: str,
    bullets: Sequence[str],
    what: str,
    why: str | None,
    source_reasons: Rows = (),
) -> dict[str, str]:
    """The draft and the labelled facts only, with literal tags escaped. Article text never reaches
    the reviewer: the rule checks compare the draft with it."""
    if not 1 <= len(bullets) <= 3:
        raise ValueError("review_story needs 1 to 3 bullets")
    return {
        "facts": _fact_lines(facts),
        "headline": _esc(headline),
        "bullets": "\n".join(f"bullets[{i}]: {_esc(bullet)}" for i, bullet in enumerate(bullets)),
        "what": _esc(what),
        "why": _esc(why or ""),
        "source_reasons": _lines(source_reasons, "- {item_id}: {why}"),
    }


def judge_source_values(*, domain: str, about_page_text: str, recent_items: Rows) -> dict[str, str]:
    """recent_items: headline, excerpt. The template writes the `<source>` tags itself, so the
    domain is attribute-escaped and every text value has literal source tags neutralised."""
    items = "\n".join(
        f"- {escape_source_tags(r['headline'])} — {escape_source_tags(r['excerpt'])}"
        for r in recent_items
    )
    return {
        "domain": html.escape(domain, quote=True),
        "about_page_text": escape_source_tags(about_page_text),
        "recent_items": items,
    }


# ---- registry -----------------------------------------------------------------------------


_PARTS: Final[dict[str, tuple[type[BaseModel], type[BaseModel], Callable[..., dict[str, str]]]]] = {
    "gate_unsure": (GateUnsureWire, GateUnsure, gate_unsure_values),
    "group_confirm": (GroupConfirmWire, GroupConfirm, group_confirm_values),
    "extract_facts": (ExtractFactsWire, ExtractFacts, extract_facts_values),
    "new_facts": (NewFactsWire, NewFacts, new_facts_values),
    "section_tiebreak": (SectionTiebreakWire, SectionTiebreak, section_tiebreak_values),
    "write_story": (WriteStoryWire, WriteStory, write_story_values),
    "review_story": (ReviewStoryWire, ReviewStory, review_story_values),
    "judge_source": (JudgeSourceWire, JudgeSource, judge_source_values),
}

for _wire, _full, _values in _PARTS.values():
    SCHEMAS[_wire.__name__] = _wire


def build_jobs() -> dict[str, JobSpec]:
    """The eight real `JobSpec`s, ready for `Router(config, providers, build_jobs())`. Built on
    call, not at import: `load_prompts()` imports this module to fill `SCHEMAS`."""
    prompts = load_prompts()
    return {
        name: JobSpec(prompts[name], wire, full, make_decoder(KEYMAPS[name]), values)
        for name, (wire, full, values) in _PARTS.items()
    }
