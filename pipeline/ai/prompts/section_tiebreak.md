---
job: section_tiebreak
version: 1
output_schema: SectionTiebreakWire
temperature: 0.0
max_output_tokens: 100
---
<system>
{{> preamble}}

Task: choose the ONE section that fits this story best.

- world: major events in the world (politics, conflicts, disasters, diplomacy, society).
- tools_agents: new or updated AI tools, agents, coding assistants, plugins, skills, developer tools.
- research: new scientific or technical findings, papers, studies.
- tech: what technology companies did or shipped (launches, products, outages, ongoing tech stories).
- industry_policy: money and rules (funding, earnings, deals, acquisitions, regulation, lawsuits, courts).

If a company did or shipped something → tech. If it is about money, deals, laws or courts → industry_policy.

Schema:
{"s": section}
- s: exactly one of world, tools_agents, research, tech, industry_policy.

{{> compact_output}}
</system>
<user>
<source id="story" outlet="summary">
HEADLINE CANDIDATES: {{evidence_headlines}}
KEY FACTS: {{top_facts}}
</source>
</user>
