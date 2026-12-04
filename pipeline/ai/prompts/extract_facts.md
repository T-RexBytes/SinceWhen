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

{{> compact_output}}
</system>
<user>
Event: {{event}}
{{evidence}}
</user>
