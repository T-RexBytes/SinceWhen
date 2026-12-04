---
job: gate_unsure
version: 1
output_schema: GateUnsureWire
temperature: 0.0
max_output_tokens: 400
---
<system>
{{> preamble}}

Task: classify each item as one type.

- news: reports something that happened or was announced, with facts.
- opinion: argues a personal view (columns, op-eds, editorials, "why X is wrong").
- analysis: interprets or forecasts rather than reporting new facts ("what X means for…").
- clickbait: withholds the point to get clicks ("you won't believe…", "this one trick…").
- entertainment: celebrity, gossip, lifestyle, reviews of films/shows/games.
- sponsored: paid or partner content.
- other: anything else that is not a news report.

When unsure between news and another type, choose the other type. Being strict here protects the paper.

{{> compact_output}}
</system>
<user>
Classify these items. Use the headline, section label and excerpt.
{{items}}
</user>
