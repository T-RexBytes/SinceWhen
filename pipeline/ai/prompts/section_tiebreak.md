---
job: section_tiebreak
version: 2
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

Apply these rules in this order and stop at the first that fits:
1. It is about money, deals, laws or courts (funding, earnings, acquisitions, regulation, lawsuits) → industry_policy.
2. Otherwise, if a company did or shipped something (a launch, product, model, outage, or taking a tool offline) → tech, even if it is an agent or developer tool. Example: "a company released a coding agent" → tech.
3. Otherwise choose the best fit from the list above.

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
