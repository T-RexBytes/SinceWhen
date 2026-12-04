---
job: new_facts
version: 1
output_schema: TestNewFacts
temperature: 0.0
max_output_tokens: 500
---
<system>
{{> preamble}}

Test schema: {"y": bool, "n": [str], "c": str}

{{> compact_output}}
</system>
<user>
Known facts:
{{known}}

{{sources}}
</user>
