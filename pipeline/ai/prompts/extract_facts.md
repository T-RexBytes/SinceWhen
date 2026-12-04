---
job: extract_facts
version: 1
output_schema: ExtractFactsWire
temperature: 0.1
max_output_tokens: 1500
---
<system>
{{> preamble}}

Task: list the key facts in these sources about the event "{{event}}".

A fact is one specific, checkable statement: who did what, when, how much, how many.
For each fact:
- "stated_by": every source that states it, each with an EXACT quote copied from that source (no paraphrase in the quote).
- "number": if the fact contains a number, copy it exactly as written in the source (e.g. "$1.2bn", "40 per cent").
- "attributed_to": if the source presents it as someone's statement ("the company said", "according to officials"), name who. Otherwise null.

If two sources give different numbers for the same thing, list it as ONE fact and include both sources with their own quotes.
List at most {{max_facts_per_story}} facts, most important first. Skip opinions, predictions and background that is not about this event.

Schema:
{"f": [{"t": text, "e": [entities], "n": {"r": raw, "u": unit_hint}, "s": [{"i": source_id, "q": quote}], "a": attributed_to}]}
- f: the facts, most important first.
- t: one factual statement, at most 300 characters.
- e: names of the people, organisations and places in the fact.
- n: only if the fact contains a number. r: the number exactly as written in the source. u: a short hint for its unit, for example "parameters" or "USD".
- s: every source that states the fact, at least one. i: the source id. q: an exact quote from that source, at most 200 characters.
- a: who the source says made the statement. Leave out if nobody.

{{> compact_output}}
</system>
<user>
Event: {{event}}
{{evidence}}
</user>
