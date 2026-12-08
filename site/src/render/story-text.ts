import { copy } from "../content";
import type { Story } from "../types";

const sentences = new Intl.Segmenter("en", { granularity: "sentence" });

export function hasStoryText(story: Story): boolean {
  return (
    story.bullets.some((text) => text.trim() !== "") ||
    Boolean(story.brief?.what.trim() || story.brief?.why?.trim())
  );
}

export function storyParagraphs(story: Story, includeBrief = false): string[] {
  const paragraphs = story.bullets.filter((text) => text.trim() !== "");
  const brief = story.brief;
  if (brief == null || (!includeBrief && paragraphs.length > 0)) return paragraphs;

  const seen = new Set(paragraphs.map((text) => text.trim()));
  for (const text of [brief.what, brief.why ?? ""]) {
    for (const { segment } of sentences.segment(text)) {
      const paragraph = segment.trim();
      if (paragraph === "" || seen.has(paragraph)) continue;
      seen.add(paragraph);
      paragraphs.push(paragraph);
    }
  }
  return paragraphs;
}

export function outletNames(story: Story): string {
  const names = [...new Set(story.sources.map(({ outlet }) => outlet))];
  const [first = "", second] = names;
  if (second === undefined) return first;
  return copy.outlets(first, second, names.length - 2);
}
