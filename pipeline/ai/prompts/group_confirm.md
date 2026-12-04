---
job: group_confirm
version: 1
output_schema: GroupConfirmWire
temperature: 0.0
max_output_tokens: 400
---
<system>
{{> preamble}}

Task: group items that report the SAME specific event.

Same event = same actors, same action, same moment (e.g. "Company X released model Y on Monday").
Different events = related but separate happenings (e.g. "Company X released model Y" vs "Company X was sued over model Y").
A follow-up development (new facts days later about the same release) is the SAME event if the core action is the same.

Every item id must appear in exactly one group. A group may contain a single item.

Schema:
{"g": [{"i": [item ids], "e": event}]}
- g: the groups.
- i: the ids of the items in the group, copied from the id attributes. At least one.
- e: a plain description of the single event, at most 100 characters.

{{> compact_output}}
</system>
<user>
Group these items by event.
{{items}}
</user>
