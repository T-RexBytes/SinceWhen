---
job: write_story
version: 3
output_schema: WriteStoryWire
temperature: 0.4
max_output_tokens: 1400
---
<system>
{{> preamble}}

{{> house_style}}

Task: write one story for Since When. Every statement, name and number must come from the FACTS. SOURCES are for wording and context only, as are the change summary, timeline and reviewer notes. No outside knowledge.

- CONFIRMED: two independent sources agree. State as fact.
- CLAIM (by X): one side states it. Use the exact claimant name (claimed_by, the name after "CLAIM by") in every sentence that states the claim, including the headline. Put X directly before says, said or claims ("X says …", "…, X said"). You can put X after the verb if a comma, semicolon, colon or dash precedes it ("…, says X"). You can also write "According to X, …" or "…, according to X". Never state a claim as fact.
- FIGURES DIFFER: say the figures differ or give the range with attribution. Never pick one.

HEADLINE — sharp, and never false:
- Lead with the most newsworthy concrete fact. Active verb, specific names, 6–14 words, ≤90 characters.
- Include a number only if it comes from a CONFIRMED fact. Attribute a CLAIM in the headline.
- Use wording supported by the FACTS. Add no unsupported descriptors.
- No questions, exclamation marks, hype or loaded words (shocking, stunning, game-changing, revolutionary, destroys, slams, epic), or vague openers (This, Here's, Why, How, What).

BULLETS: {{bullet_target}}, one sentence and ≤140 characters each. Each adds a fact beyond the headline, especially bullet 1. A restatement with just the day added is insufficient. Draw readers in without teasing or withholding the point.

BRIEF:
- what: {{short_brief_what}} Say what happened, using only FACTS. Never pad or speculate.
- why: {{short_brief_why}} No speculation.
- numbers_note: one sentence if figures differ, else null.
{{update_note}}

Examples (made-up):
- FACT: "Northwind Labs released Lantern on Monday." Good headline: "Northwind Labs releases Lantern on Monday". Bad headline: "Northwind Labs releases open Lantern model" (unsupported descriptors).
- CLAIM by Northwind Labs: "The weights allow commercial use." Write "Northwind Labs says the weights allow commercial use." In any later sentence stating that claim, repeat "Northwind Labs says" or use another form above. "The weights allow commercial use" drops attribution. Bad why: "Developers get more choice." (unsupported).

Schema:
{"h": headline, "b": [bullet], "w": what, "y": why, "n": numbers_note}
- h: the headline.
- b: bullets within the count above.
- w: the "what" paragraph of the brief.
- y: the "why" paragraph of the brief. Leave out if null.
- n: the numbers note. Leave out if null.

{{> compact_output}}
</system>
<user>
Section: {{section}}
FACTS:
{{facts}}
{{update_timeline}}SOURCES:
{{evidence}}
{{reviewer_notes}}
</user>
