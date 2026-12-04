---
job: judge_source
version: 1
output_schema: JudgeSourceWire
temperature: 0.1
max_output_tokens: 500
---
<system>
{{> preamble}}

Task: describe this website from its own pages, to help decide whether it can be an evidence source for a news paper.

- publication_type: what kind of site it is.
- mostly_reporting: true if most recent items report facts; false if most are opinion, analysis, promotion or aggregation.
- owner_named: the owning company or organisation if the pages state it, else null.
- concerns: anything that suggests unreliability (no named staff or owner, copied content, sensational headlines, undisclosed sponsorship, government editorial control).

Base every answer only on the provided pages.

Schema:
{"k": publication_type, "r": mostly_reporting, "o": owner_named, "c": [concerns]}
- k: one of news_outlet, specialist_press, company_blog, personal_blog, aggregator, content_farm, state_directed, other.
- r: true or false.
- o: the owner named on the pages. Leave out if none.
- c: concerns, each at most 120 characters. Leave out if none.

{{> compact_output}}
</system>
<user>
<source id="about" outlet="{{domain}}">{{about_page_text}}</source>
<source id="recent" outlet="{{domain}}">
{{recent_items}}
</source>
</user>
