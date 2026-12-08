# Block: A4 Verifier

> **Where things stand (2026-12-08):** this document is the full design, including parts that are not built yet. The live paper runs without AI. Not live yet: AI text, story memory and updates, re-checking of unconfirmed stories, the Sunday week view, checkpoints and resume. `TASKS.md` says what is built.

| | |
|---|---|
| **Kind** | Agent (rules decide; AI only extracts facts) |
| **Implements** | FR-BAR-01 … FR-BAR-08, FR-SRC-02, FR-SRC-05, FR-SRC-09, FR-LEG-06, FR-CON-05 |
| **Refs** | PF §6.4 · AR §8.4, §7.4 · TRD §6.7, §7.2, §7.4–7.6, §12 · `PROMPTS.md` §3 |
| **Code** | `pipeline/agents/a4_verifier.py`, `pipeline/rules/{bar,matchback,independence,numbers,entities}.py`, `pipeline/rules/facts.py` |
| **Tasks** | T-M1-13, T-M1-14, T-M1-14a, T-M2-07, T-M2-15, T-M2-16, T-M4-05 |

**This is the heart of the paper. Changes here need the owner's approval (AGENTS.md §3 rule 2).**

## Purpose
Decide which candidates are printed and which go to Forming, and label every fact.

## Input → output
- In: candidates from A3 (+ their items), current registry and pending Forming evidence
- Out: `list[Story]` with `bar`, `independent_count`, `places_found`, `verified`, `facts[]`

**As built (T-M1-14).** A `Story` also needs a section, headline and bullets that later blocks write, so `run` returns `list[VerifiedCandidate]`: `candidate_id`, `event_hint`, `item_ids`, `places_found`, `independent_count`, `verified`, `bar`, `facts` (final `Fact`s), `texts` (item ID → `SourceText`: origin `article` or `excerpt`, SHA-256 of the normalised text, and the text itself in memory only) and `extracted` (an extractor ran and its output was matched and labelled). Signature: `run(ctx, candidates, items, registry, *, fetcher=None, extractor=None)`; `items` is every item of the edition so `republished_of` resolves, `registry` gives tier, name, role and the paywall flag. The bar is `rules/bar.py` (over `independence.py`); quote match-back is `rules/matchback.py` (whole words and whole figures: "40 billion" is not found in "140 billion"); labels are `rules/facts.py`.

**The `extract_facts` seam (T-M2-07).** `FactExtractor.extract(request: ExtractionRequest) -> Sequence[ProposedFact]`. The request holds the candidate ID, the event hint, `max_facts` and one source per counted evidence owner group (item ID, outlet, time, headline, excerpt, origin, text). With no extractor, with `ctx.no_ai`, or when the extractor raises `ProviderError` or `QuotaExhausted`, the story gets no facts and still prints. A4 truncates the result to `max_facts_per_story`, matches every quote to the text of the source it names, and labels with rules; nothing the extractor returns reaches the bar. There is no other way in: `run` has no `proposer` argument (removed, review audit 2026-12-07), so with `ctx.no_ai` no callback can run. Tests give fixture proposals through a fake `extractor` with `no_ai` off.

**Wired (T-M2-07).** `pipeline/agents/a4_extractor.py` `AiFactExtractor(ctx)` is the `FactExtractor` over `ctx.ai`: it renders the `extract_facts` job input with `extract_facts_values` (every source is wrapped with the prompt loader's escaping, so page text cannot close its `<source>` tag; the event hint is flattened), cuts each source to its share of `paragraph_token_budget` (leading paragraphs; ranking and dedupe stay T-M2-15), runs the job with the step deadline and returns the validated output as `ProposedFact`s. A4 then truncates, matches back and labels as above. The caller passes `extractor=AiFactExtractor(ctx)` when AI is on; the orchestrator (which runs with `no_ai`) passes none, so the live build is unchanged. `QuotaExhausted` and `ProviderError` leave the story with no facts and `verify.ai_unavailable` is logged; Print/Forming is identical with the AI on, off or failing (`tests/test_a4_extractor.py`).

**Until T-M2-15:** only Print stories are enriched (article text, then facts); Forming stories carry the bar only. A story is first read for agency copies (Part 1), and one that drops to Forming there is not enriched. Paragraph ranking, de-duplication, unchanged-repeat reuse and the score-bound selection are not built, and `verify.select` is not logged yet.

**Deadline.** The bar is decided for every candidate first, rules only, and is never gated by the deadline, so no Forming or Print story is lost to it. A4 checks the deadline before each story, before each page fetch and before carrying enrichment. A Print story whose enrichment runs past the deadline carries no texts or facts (`extracted = false`). `verify.deadline` logs the counts.

**Checkpoints.** `VerifiedCandidate.texts` is bulky third-party text and must never be checkpointed or logged: store only `SourceText.sha256` (TRD §9.1).

**Unregistered evidence.** An item marked evidence whose source is not an evidence source in the registry in use now is counted as discovery (a place, never evidence, never a fact source) and logged as `verify.unregistered_evidence`.

## Carry-over
Use the A5 event match to join unexpired pending entries to fresh candidates. Re-check the combined items on every build, including pending entries with no new match. Deduplicate by Item ID. Use current registry owners and roles, exclude sources missing from the registry, and resolve wire credit and republished copies across both sets. A known copy cannot gain independence just because its original expired or was removed.

Keep bounded items with source-linked short quotes on `data` (TRD §4.7). Use normal match-back against eligible source text, re-fetching under FR-LEG-06 and using the normal excerpt fallback. Keep the original `first_seen` on re-check. Keep pending evidence until first approved print or expiry, including entries outside the display cap. Expire it at 7 days.

## Part 1: the bar (rules only, no AI)
For each candidate:
1. Collapse items by `owner_group` from the current registry for every registered source. A republished copy counts for its original's owner group.
2. `places_found` = distinct owner groups across discovery + evidence items.
3. `independent_count` = distinct owner groups across **evidence** items.
   Both counts are taken after a merge-only step (TRD §7.2): counted groups of two items with identical normalised headlines (the same words, in any order) are joined, and an item's group is joined with the wire it explicitly credits. The unions are built from all the story's items (discovery and evidence) and serve both counts, so the counts can only be lower than the plain distinct-group counts, never below 1 when those are at least 1. The same counts decide fact labels.
   **Agency copies in article pages (merge-only, rules only).** A story that passes this count is read again with what its downloaded pages say (`rules/copies.py`, config `agency_copies` in `grouping.yaml`). Two signals add unions to the same merge step: (1) an item whose page credits an agency for the whole report, in a dateline (`PARIS (AFP) -`), a byline line (`By Reuters Staff`) or a closing credit line (`(FRANCE 24 with AFP)`, `- PTI`), is joined with that agency's owner group; a passing attribution ("told Reuters", "Reuters reported", "according to AFP", "Photo: Reuters", "The Associated Press contributed to this report") is never a credit, because a name must open a dateline or be the whole of a short line in the first 1,500 or last 400 characters; (2) two items whose pages have substantially the same text are joined: both pages at least 100 words, and at least half of the shorter page's 8-word sequences also occur in the other (case, punctuation and spacing ignored). Independent reports of one event shared at most 15% in the 2026-12-06 sample; reprints with a new headline share most of it. Agency names, zones and thresholds are in `grouping.yaml` `agency_copies`; every `wire_credits` owner group must be listed there. An item crediting several agencies joins only the one most named in the story, so two agencies never merge through an outlet that cites both. The pages are the ones fetched for the story's evidence picks (one per counted owner group), read once: nothing extra is downloaded, and plain Forming stories are not fetched. A source that is paywalled, blocked by robots.txt or could not be downloaded gives only its excerpt, which is never compared, and counting stays as before; the same holds for stories left unread when the deadline passes. **The evidence can only merge owner groups, so a count can only fall: a Forming story never becomes Print and a Claim never becomes Confirmed** (property tests in `tests/test_rules_copies.py` and `tests/test_a4_verifier.py`). `VerifiedCandidate.copies` carries the evidence (item IDs and agency owner groups, never text) so fact labels (`LabelRules.copies`) and A8's headline-number check count independence the same way.
4. `verified` = `independent_count ≥ 1`.
5. **Print** if `places_found ≥ 2` **and** `verified`; else **Forming**.

## Part 2: facts (only for stories that will be shown)
The bar (Part 1) is decided for every candidate. AI work is done only for stories that will actually be shown. This is exact (TRD §6.7 item 5): a story that cannot place in any section is never shown, so skipping its extraction changes nothing. This answers whether **Forming** stories are extracted: yes, but only the ones that make the Forming cap.

0. **Select** (before any fetch or AI call):
   - **Unchanged repeat:** a returning story whose source-article set and article-text hashes equal the stored edition's reuses the stored facts: no `extract_facts` call (and A5 makes no `new_facts` call). The hashes come from the stored edition; missing or different hashes take the normal path.
   - **Score bounds:** `confirmed_facts` is the only AI-dependent score input (TRD §7.7), and A4 truncates the `extract_facts` output to `max_facts_per_story` (`budget.yaml`, most important first), which is what makes the bound sound. For each story compute the score with `confirmed_facts = 0` (lower bound) and with `confirmed_facts = max_facts_per_story` (upper bound). **Update stories:** facts already stored or reused count toward the bound, so the upper bound is the stored count plus `max_facts_per_story`, and a reused repeat has exactly its stored count. Extract only for a story whose upper bound can still reach a shown slot under the Trending cap, the section caps and the Forming cap, taking ties and Trending removal into account (when unsure, extract). A story with no stored facts and fewer than 2 independent owner groups cannot have Confirmed facts, so its bounds are equal.
   - **Unresolved section ties:** the section is AI-dependent when the rules leave a tie that only `section_tiebreak` resolves. For such a story compute the bounds across **every candidate section** and extract if the story could place in **any** of them; skip only if its upper bound cannot reach a shown slot in all of them.
   - **Forming:** a Forming story always has fewer than 2 independent owner groups, so its score is fixed. Rank Forming stories first, then extract for the top `forming_cap` only.
1. **Article text.** Resolve linked copies to their originals before picking one evidence item per owner group, preferring tier 1, then earliest. Only items inside the candidate are picked: an original outside it gives its owner group for counting and nothing else. A copy with a wire credit and no link remains eligible for its credited wire's group. Skip fetching sources marked `paywalled` and pages disallowed by robots.txt (FR-SRC-09). Decode fetched HTML and reject entity declarations (`<!ENTITY`), doctypes with an internal subset and, in XHTML, any DTD (TRD §12) before extracting main text with trafilatura. Suppress parser diagnostics that may expose page text. Use headline + excerpt for skipped or failed fetches, non-HTML responses, rejected HTML and pages with no extractable text.
2. **Relevant paragraphs:** split into paragraphs; rank by embedding similarity to the event hint; **if `paragraph_dedupe.enabled` (default on), remove identical or normalised-identical paragraphs across the sources** (wire copies, press releases), keeping a provenance list of every source that had each; keep the top paragraphs up to ~2,500 tokens total (`paragraph_token_budget`). Near-duplicates by local embeddings are removed too only if `near_duplicate_paragraphs.enabled` (default off; turned on only after the eval harness shows no loss of text quality).
3. **Extract:** `extract_facts` AI job; **truncate the result to `max_facts_per_story`** facts (the prompt asks for no more; extra facts are dropped, least important last). AI unavailable → no extracted facts (story still printable; A8 uses plain fallback).
4. **Match back (FR-BAR-07):** each `stated_by.quote` must appear in that source's text (whitespace- and quote-normalised). A quote from a de-duplicated paragraph is matched against **every** source in its provenance list. The labelling rules are unchanged, but this can credit more sources to a fact than the un-deduplicated run did, because the freed paragraph budget changes what the model sees (so deduplication is evaluated, not exact: TRD §6.7 item 3). Unmatched quotes are removed and a fact with no matched quote is discarded. A quote must preserve whole words and whole figures, including currency prefixes, signs and ranges (TRD §7.6). A stating quote must support every figure in the proposed fact. For unread figures such as “two million”, it must contain the whole figure as written, and those figures cannot earn confirmation. Every capitalised name in the fact text must appear in each quote that states the fact; a quote missing one does not state it. A figure keeps its measurement unit ("5 km"), so "5" does not match inside it.
5. **Normalise numbers** with `rules/numbers.py`.
6. **Label (TRD §7.6):**
   - **confirmed:** matched quotes from ≥ 2 distinct evidence owner groups, numbers equal
   - **figures_differ:** ≥ 2 evidence owner groups, same entities and unit, unequal numbers → keep every value with its source
   - **Review audit 2026-12-07 (stricter only):** a quote states a fact only if it supports the statement itself (content words by stem, and each figure bound to the fact's words in its own clause); a stating quote that carries an attribution ("says", "said", "according to", "announced", ...) keeps the fact a Claim even with no `attributed_to`; every figure in the fact text is compared across sources, not only `number`; a fraction such as "1/2" is one unread quantity. True facts the quotes only paraphrase ("launched" against "released") are now Claims: see TRD §7.6.
   - **claim:** otherwise; `claimed_by` = `attributed_to` if given, else the outlet
   - Rules: `rules/facts.py` (`label_fact`), with the strict readings listed in TRD §7.6; fixtures: `fixtures/rules/facts.json`.
   - **For A7/A8:** a `claim`'s `source_item_ids` list only the items that state it; items whose figures conflict with it are left out, so a Claim must never be written as uncontested or as confirmed. Non-numeric contradictions ("Wednesday" against "Friday") are not detected by rules.
7. Discovery items are never used as fact sources.

## Config
`fetch.yaml` (article fetching); `grouping.yaml` `agency_copies` (agency names with owner groups, credit zones, same-text threshold); in `budget.yaml`: `paragraph_token_budget`, `max_facts_per_story`, `near_duplicate_paragraphs`.

## Logging
`verify.story {candidate_id, places_found, independent_count, bar}`, `verify.select {extracted, skipped_repeat, skipped_cannot_place}`, `verify.facts {extracted, matched, discarded, labels, paragraphs_deduped}`, `verify.fetch {allowed, blocked_robots, paywalled, failed}`, `verify.copies {checked, with_evidence, lowered, forming}` (stories read for copies, those with a credit or same-text finding, those whose count fell, those that dropped from Print to Forming).

## Required fixtures (one test each)
| Fixture | Expected |
|---|---|
| Found in 1 place | Forming |
| 2 discovery places, no evidence | Forming |
| 2 outlets, same owner, no other place | Forming |
| Wire story + 3 republished copies, nothing else | Counts as 1 place → Forming |
| Two outlets, one headline, different excerpts | Counts as 1 place → Forming |
| Wire original + its credited copy, with the wire's first item an unrelated reprint of another agency | Counts as 1 place → Forming |
| Two outlets, different headlines, each page credits one agency in its dateline, byline or closing line | Counts as 1 place → Forming |
| Two outlets, different headlines and credits, substantially the same page text | Counts as 1 place → Forming |
| Pages that say "told Reuters" or "Reuters reported" inside their own text | No merge: Print |
| A page that could not be downloaded, is paywalled or blocked by robots.txt | Counted as before |
| Fact stated only by two copies of one agency report | Claim, never Confirmed |
| 1 discovery + 1 evidence (different owners) | Print |
| Day 1 Forming, day 3 independent corroboration | Passes the same bar on day 3; first print is New |
| Carry-over copy, same current owner or missing source | No extra independent place |
| A saved quote fails match-back | Discard the unmatched quote |
| Pending evidence reaches 7 days | Exclude it from re-check and prune it |
| Fact in 2 independent evidence sources | Confirmed |
| Fact in 1 evidence source | Claim |
| Different numbers in 2 sources | Figures differ, both values |
| AI-invented fact with no matching quote | Discarded |
| Paywalled source: fact only behind paywall | Not confirmed from it |
| robots.txt disallows | Page not fetched |
| Same paragraph in 3 sources | Sent once (dedupe on); the fact is matched to all 3; Print/Forming decisions and independence rules unchanged |
| Fact list longer than `max_facts_per_story` | Truncated to the cap before match-back |
| Update story with stored facts; section tie that could go either way | Upper bound includes the stored facts; bounds are computed in every candidate section |
| Story whose best possible score cannot reach a shown slot | No `extract_facts` call; layout identical to extracting for every story |
| Forming story outside the top 5 | No `extract_facts` call |
| Unchanged repeat (same articles and hashes) | Stored facts reused; no call |

## Done when
Every fixture above passes with AI **on and off**, and the Print/Forming decisions are identical at every quality level. The layout is identical with the savings on and off, and the published text is identical with the exact savings (TRD §6.7 items 1, 2, 5, 6) on and off. Paragraph dedupe (item 3) keeps the bar and layout identical, and the eval harness (T-M2-18) checks its effect on text quality.

## Prompt v2 (T-M2-20)
`extract_facts` v2 asks for one candidate fact with one `stated_by` entry per source, including when sources give different figures. Each quote keeps the entities and its figure together, and `number.raw` is the exact figure span from the quote, including its scale and unit words ("40 billion parameters"), so the rules can parse it. Match-back and the labelling rules decide whether the quotes support the candidate and whether it is labelled Figures differ.

## Don't
- Let AI output influence Print/Forming
- Count discovery items as evidence
- Use outside knowledge to "fix" facts
