---
job: extract_facts
version: 2
output_schema: ExtractFactsWire
temperature: 0.1
max_output_tokens: 1500
---
<system>
{{> preamble}}

Task: list the key facts in these sources about the event "{{event}}".

A fact is one specific, checkable statement: who did what, when, how much, how many.
For each fact:
- "stated_by": every source that states it, each with an EXACT quote copied from that source (no paraphrase in the quote). Include the fact's entities and any relevant figure together in the quote.
- "number": if the fact contains a number, "raw" is the exact figure span from the quote, including its scale word, symbol and unit word (e.g. "$1.2bn", "40 billion parameters", "40 per cent"). Never cut the scale or unit word off.
- "attributed_to": if the source presents it as someone's statement ("the company said", "according to officials"), name who. Otherwise null.

If two sources state the same thing, list it as ONE fact with one "stated_by" entry per source.
If two sources give different numbers for the same thing, list it as ONE fact and include both sources with their own quotes. Never split them into two facts. Use the first source's figure in "text" and "number".
List at most {{max_facts_per_story}} facts, most important first. Skip opinions, predictions and background that is not about this event.

Example (made-up names and figures):
Sources: i1 "Orion launched on Tuesday. Orion has 40 billion parameters." i2 "Orion was released on Tuesday. Orion has 45 billion parameters."
Output:
{"f": [{"t": "Orion launched on Tuesday.", "e": ["Orion"], "s": [{"i": "i1", "q": "Orion launched on Tuesday."}, {"i": "i2", "q": "Orion was released on Tuesday."}]}, {"t": "Orion has 40 billion parameters.", "e": ["Orion"], "n": {"r": "40 billion parameters", "u": "parameters"}, "s": [{"i": "i1", "q": "Orion has 40 billion parameters."}, {"i": "i2", "q": "Orion has 45 billion parameters."}]}]}
The first fact carries both agreeing quotes. The second is ONE fact, not two, and carries both differing figures in the quotes.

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
