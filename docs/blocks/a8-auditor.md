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
- `run(ctx, AuditInput)` takes the original A7 inputs, including the evidence registry used by A4, and A7's draft results. It uses the same layout and brief selection when calling A7 for a rewrite.
- `AuditResult` contains approved copy keyed by story ID and the IDs to drop. Build integration and Story Memory remain with the caller.

## Rule checks (always run, every quality level)
1. **Names and numbers (FR-CNT-06):** check the headline and each sentence of every bullet, *what* and *why* against both eligible evidence and labelled facts. Check each source reason against its own evidence item and the facts that cite it. The generic “Evidence report” label carries no factual assertion. Use spaCy, capitalised tokens, aliases, and the existing number rules for value, unit and what the number measures. Any offending sentence fails the draft.
2. **Confirmed facts:** re-match the names and figures of each Confirmed fact in statements from at least two of its cited, independent evidence sources. Count copies and wire credits using the evidence from A4. Quotes in the draft must match source text verbatim under the existing match-back normalisation.
3. **Claims:** a sentence matching a Claim must name the claimant as the speaker using its own attribution (`says`, `said`, `claims`, `according to`). An attributed claim can support its own figures in the body. Headline figures still require Confirmed facts.
4. **Figures differ:** reject sentences that use a disputed value. Drafts can describe the disagreement in words, subject to review.
5. **Headline (TRD §7.8):** all 7 checks.
6. **Limits (TRD §7.9):** 1 to 3 bullets for AI drafts, 0 to 3 for plain fallback. Each bullet is one sentence of ≤ 140 characters and the first must add information beyond the headline. Check the brief against its layout. Few-fact and trimmed copy may use the configured lower minima. The applicable maxima still hold. Source lines must refer to eligible evidence and stay within 100 characters.

## AI second review
- **Rules first, always.** `review_story` is called only after every rule check has passed. A8 may delete failing bullets, individual What sentences or the whole Why, plus following sentences that lean on removed text. It rechecks the remainder with the same headline, at least one bullet and non-empty What. If it still fails, A8 rewrites once with the rule reasons, checks and tries trimming again, then uses plain fallback (TRD §6.7 item 4). When the facts themselves fail their re-check, a rewrite cannot help, so the story goes straight to plain text. A sentence that drops or adds a "not" against the fact closest to it in words fails by rule. This is **not output-identical**: the rewrite lacks the notes a reviewer would have added, so the text can differ. The bar and layout are unchanged, and the eval harness (T-M2-18) checks text quality.
- After rules pass at quality levels 0–2, call `review_story` with both the draft's writer provider and writer maker excluded (FR-AI-02). Recompute exclusions from the rewritten draft. The compact reply must decode to `pass: true` with no problems to approve. Empty, malformed and contradictory replies provide no approval.
- The reviewer checks semantic support, including the action an actor took, the object a number describes, whether a denial was preserved, and whether *why* adds a cause. It gets the labelled facts and the draft, never article text: the rule checks compare quotes, names and numbers with the articles. This keeps outside text away from the last gate and a review at about 2,000 tokens.
- Skip review at level 3, when writer provenance is missing, or when the router has no available independent reviewer. Log the reason. An untrimmed standard draft remains eligible when it passes rules, uses whole Confirmed statements found verbatim in the evidence and has generic evidence reasons. Use `write_plain` for other drafts when review is skipped. Level 4 and no-AI runs use `write_plain` directly.
- **Batching** is deferred to T-M2-19, after the evaluation harness.

## Outcomes
```
pass rules (possibly after trim) + pass review        → approved
review skipped                  → approve untrimmed verbatim confirmed copy, otherwise plain fallback
fail after check and trim (first draft)               → back to A7 once, with reasons as reviewer_notes
fail after check and trim (rewrite)              → plain fallback
plain fallback fails rules      → drop (logged)
```

## Plain fallback (`a8_auditor.py`, `write_plain`)
- **Headline:** candidate headlines from evidence items (tier 1 first, then tier 2, then the earliest), cleaned (outlet suffixes like " - Reuters" removed, only for outlets in the registry); the first that passes all 7 headline checks. Claims in it must already carry attribution from the source text, with the claimant as the speaker beside the attribution word, even when the headline leaves the claimant out. A headline that opens with an unresolved pronoun (It, They, He, ...) fails. Never cut or reworded.
- **Bullets (owner decision 2026-12-06):** keep up to 3 passing sentences verbatim from the evidence text (whitespace collapsed, nothing else changed). A passing headline still gives a card with its evidence links when there are zero passing sentences. Article text is read by paragraph (a line break is a hard boundary; a heading, caption or byline with no closing `.`, `!` or `?` gives no sentence), and only the first 12 sentences (`limits.yaml`, `bullets.eligible_sentences`) are eligible. They are ranked by position in the article first (the opening carries the news), then by word overlap with the event hint and the headline, from at least 2 different outlets (owner groups, not articles) where possible. **A fact's own text is never a bullet:** it is AI-written and the rules check only its names and numbers. A sentence is skipped unless it is complete and one sentence (a capital letter after an abbreviation such as "U.S." may start a second one, so it is skipped too) of at most 140 characters, has no `?`, `!`, ellipsis or banned word, has balanced quotes and brackets, is no site notice (cookies, tracking, subscribe, "this content", ...) or staff bio (`banned_words.yaml`), shares at least 2 key words with the event hint and the evidence headlines (outlet names left out; one is a name when the headlines have names), is not the headline or another bullet, does not open with a pronoun or connective, and holds no number that a confirmed fact lacks for the same quantity (number words included). It must not state a `claim` fact without the source's attribution, or a `figures_differ` value. Nothing is shortened or joined.
- **Brief:** unless the story is a card only (Forming at level 1 and above), *what* = the lead sentences of the best source while each passes the same sentence checks, within the short-brief limit (30 to 60 words, `limits.yaml`), because *why* is omitted and a brief without *why* is a short brief (TRD §4.5). A source with too little usable text gives `brief = None` (a card). `numbers`, `confirmed` and `claimed` list the facts the shown text states.
- **Headline numbers, AI off (owner decision 2026-12-06):** when no facts were extracted for the story, a headline number passes check 5 if two independent evidence owner groups (A4's counting: copies and wire credits count for the original) both state the same figure for the same thing (noun or unit, or for a year the same event word and name); every number must pass; any other figure for the same thing rejects it; unclear rejects. With facts present, check 5 is unchanged. Bullets and the brief keep the confirmed-fact number rule.
- **Source lines:** at least one evidence source is required. Use "Report from {outlet}" for each evidence source ("Source report" if the outlet name makes it too long).
- `written_by = plain`.
- **Drop:** when no candidate headline passes or there is no usable evidence item, `FallbackResult.text = None` with the reasons and the caller logs the drop.

## Logging
`audit.story {id, result: approved|trimmed|rewrite|fallback|dropped, checks_failed[], check_samples}`, `audit.end {approved, rewrites, fallbacks, dropped}`.

## Tests
- One fixture per rule check failure (incl. each bad headline in `PROMPTS.md` §6.1)
- Rewrite path then pass; rewrite path then fallback; fallback failing → drop
- Writer exclusion respected (provider and maker)
- A draft that fails a rule never reaches `review_story` (FakeProvider records no call)
- Scripted reviewer rejections for semantic defects and no article text in the review
- Fixture editions: **0 unsupported names or numbers** in approved stories

## Done when
All tests pass and the regression check reports zero violations on every fixture edition.

## Prompt v2 (T-M2-20)
`review_story` checks support against FACTS. Unsupported details include added descriptors, speculation or significance in `why` that no FACT states, and outside knowledge. Details supported by FACTS can still trigger other checks, such as a claim written without attribution. Trimmed copy requires independent approval.

## Don't
- Skip rule checks at any level
- Approve a draft whose headline failed any check
