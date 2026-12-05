---
job: gate_unsure
version: 2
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
Every input id must appear exactly once in `items`.

Schema:
{"r": [{"i": id, "t": type, "y": reason}]}
- r: the `items` list: one entry per input item, every input id exactly once, in any order.
- i: the item id, copied from the id attribute.
- t: one of news, opinion, analysis, clickbait, entertainment, sponsored, other.
- y: a short reason, at most 120 characters. Only when t is not news.

{{> compact_output}}
</system>
<user>
Classify these items. Use the headline, section label and excerpt.
{{items}}
</user>
