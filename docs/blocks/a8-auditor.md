# Block: A8 Auditor

| | |
|---|---|
| **Kind** | Agent (rules first; AI second review by a different company) |
| **Implements** | FR-CNT-02, FR-CNT-03, FR-CNT-04, FR-CNT-05, FR-CNT-06, FR-BAR-06, FR-AI-02, FR-AI-04 |
| **Refs** | PF §6.8 · AR §8.8, §7.4 · TRD §6.4, §6.7, §6.8, §7.8–7.9 · `PROMPTS.md` §7 |
| **Code** | `pipeline/agents/a8_auditor.py`, `pipeline/rules/headlines.py`, `pipeline/rules/text_limits.py` (the plain fallback is in `a8_auditor.py`, `write_plain`) |
| **Tasks** | T-M1-16, T-M2-10, T-M2-17, T-M2-19 |

## Purpose
Treat every draft as untrusted. Approve, send back once, replace with plain fallback, or drop.

## Input → output
- In: stories with drafts (or marked for fallback)
- Out: approved stories (final text), dropped story IDs; approved stories queued for Story Memory

## Rule checks (always run, every quality level)
1. **Names and numbers (FR-CNT-06):** every entity (spaCy + capitalised tokens) and every number (normalised) in headline, bullets, what, why must appear in the story's evidence text. Offending **sentences** are removed. If the headline fails → fail the draft.
2. **Confirmed facts:** each fact shown as confirmed re-matches ≥ 2 independent evidence sources.
3. **Claims:** a sentence that contains a `claim` fact's key content must contain an attribution (`says`, `said`, `claims`, `according to`) with the claimant → else fail.
4. **Figures differ:** a sentence may not state just one of the differing values without "figures differ"/range wording → else fail.
5. **Headline (TRD §7.8):** all 7 checks.
6. **Limits (TRD §7.9):** 3 bullets, one sentence each, ≤ 140 chars; what/why word counts (or short-brief limits); source lines ≤ 100 chars.

Removing sentences can break limits (e.g. *what* drops under 60 words): that's a fail.

## AI second review
- **Rules first, always.** `review_story` is called only after every rule check has passed. A draft that fails a rule goes straight to the rewrite path with the rule reasons as `reviewer_notes`, and no review call is made (TRD §6.7 item 4). This is **not output-identical**: the rewrite lacks the notes a reviewer would have added, so the text can differ. The bar and layout are unchanged, and the eval harness (T-M2-18) checks text quality.
- After rule checks pass, at quality levels 0–2: `review_story` with `exclude_providers = {story.ai_provider}` and `exclude_makers = {the writer model's maker}`: the reviewer is a different company from the writer (FR-AI-02). Missing writer provenance → no independent review is possible, so skip the review. The draft stays eligible to print (rules already passed), and the skip is logged with its reason.
- **Batching** (`batching.review_story`, default off): review 3–4 rule-passing drafts per call (`review_drafts_per_call`), grouped so the reviewer's provider and maker differ from every writer in the batch. Turn it on only if the eval harness scores it at or above the baseline.
- Level 3+: skipped (rules only).
- AI unavailable → skipped (rules already passed).

## Outcomes
```
pass rules + pass review        → approved
fail (first time)               → back to A7 once, with reasons as reviewer_notes
fail (second time)              → plain fallback
plain fallback fails rules      → drop (logged)
```

## Plain fallback (`a8_auditor.py`, `write_plain`)
- **Headline:** candidate headlines from evidence items (tier 1 first, then tier 2, then the earliest), cleaned (outlet suffixes like " - Reuters" removed, only for outlets in the registry); the first that passes all 7 headline checks. Claims in it must already carry attribution from the source text, with the claimant as the speaker beside the attribution word, even when the headline leaves the claimant out. A headline that opens with an unresolved pronoun (It, They, He, ...) fails. Never cut or reworded.
- **Bullets:** 3 sentences taken verbatim from the evidence text (whitespace collapsed, nothing else changed). Article text is read by paragraph (a line break is a hard boundary; a heading, caption or byline with no closing `.`, `!` or `?` gives no sentence), and only the first 12 sentences (`limits.yaml`, `bullets.eligible_sentences`) are eligible. They are ranked by position in the article first (the opening carries the news), then by word overlap with the event hint and the headline, from at least 2 different outlets (owner groups, not articles) where possible. **A fact's own text is never a bullet:** it is AI-written and the rules check only its names and numbers. A sentence is skipped unless it is complete and one sentence (a capital letter after an abbreviation such as "U.S." may start a second one, so it is skipped too) of at most 140 characters, has no `?`, `!`, ellipsis or banned word, has balanced quotes and brackets, is no site notice (cookies, tracking, subscribe, "this content", ...) or staff bio (`banned_words.yaml`), shares at least 2 key words with the event hint and the evidence headlines (outlet names left out; one is a name when the headlines have names), is not the headline or another bullet, does not open with a pronoun or connective, and holds no number that a confirmed fact lacks for the same quantity (number words included). It must not state a `claim` fact without the source's attribution, or a `figures_differ` value. Nothing is shortened or joined.
- **Brief:** unless the story is a card only (Forming at level 1 and above), *what* = the lead sentences of the best source while each passes the same sentence checks, within the short-brief limit (30 to 60 words, `limits.yaml`), because *why* is omitted and a brief without *why* is a short brief (TRD §4.5). A source with too little usable text gives `brief = None` (a card). `numbers`, `confirmed` and `claimed` list the facts the shown text states.
- **Headline numbers, AI off (owner decision 2026-12-06):** when no facts were extracted for the story, a headline number passes check 5 if two independent evidence owner groups (A4's counting: copies and wire credits count for the original) both state the same figure for the same thing (noun or unit, or for a year the same event word and name); every number must pass; any other figure for the same thing rejects it; unclear rejects. With facts present, check 5 is unchanged. Bullets and the brief keep the confirmed-fact number rule.
- **Source lines:** "Report from {outlet}" for each evidence source ("Source report" if the outlet name makes it too long).
- `written_by = plain`.
- **Nothing passes:** no candidate headline, or fewer than 3 bullets, or no evidence item gives `FallbackResult.text = None` with the reasons: the caller drops the story (logged). It never prints weaker text.
- With no facts (AI extraction off), no headline or sentence with a number passes, and no claim is known; only the sources' own unnumbered statements are used, so an ordinary story with a number-free headline and three number-free sentences is still written.

## Logging
`audit.story {id, result: approved|rewrite|fallback|dropped, checks_failed[]}`, `audit.end {approved, rewrites, fallbacks, dropped}`.

## Tests
- One fixture per rule check failure (incl. each bad headline in `PROMPTS.md` §6.1)
- Rewrite path then pass; rewrite path then fallback; fallback failing → drop
- Writer exclusion respected (provider and maker)
- A draft that fails a rule never reaches `review_story` (FakeProvider records no call)
- Batched review: no draft is reviewed by its writer's company
- Fixture editions: **0 unsupported names or numbers** in approved stories

## Done when
All tests pass and the regression check reports zero violations on every fixture edition.

## Prompt v2 (T-M2-20)
`review_story` v2 checks support against FACTS. Unsupported details include added descriptors, speculation or significance in `why` that no FACT states, and outside knowledge. Details supported by FACTS can still trigger other checks, such as a claim written without attribution. The 60-word `what` minimum is unchanged: a story whose FACTS cannot support it goes to the plain fallback card.

## Don't
- Skip rule checks at any level
- Approve a draft whose headline failed any check
