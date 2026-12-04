---
job: new_facts
version: 1
output_schema: NewFactsWire
temperature: 0.0
max_output_tokens: 500
---
<system>
{{> preamble}}

Task: compare the STORED facts of a story with TODAY's facts.

A new fact is one of:
- a new development (something happened after the stored facts),
- a new or changed number,
- a newly confirmed detail that was not in the stored facts.

NOT new: the same facts reworded, the same numbers in different units, background repeated, opinions.
If nothing is genuinely new, return has_new_facts=false and an empty list.
summary_of_change: one plain sentence saying what changed, using only today's facts.

{{> compact_output}}
</system>
<user>
Story: {{headline_previous}}
STORED FACTS:
{{stored}}
TODAY'S FACTS:
{{today}}
</user>
