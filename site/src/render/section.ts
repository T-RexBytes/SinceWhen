import { copy, sectionLinks } from "../content";
import type { ReaderSection } from "../prefs";
import type { Edition } from "../types";
import { renderCard } from "./card";
import { element } from "./dom";

export function renderEditionSections(
  edition: Edition,
  now: number,
  hidden: readonly ReaderSection[] = [],
): HTMLElement[] {
  const trendingIds = new Set(edition.trending.map((story) => story.id));

  return sectionLinks
    .filter(({ id }) => !hidden.includes(id))
    .map(({ id, title }) => {
      const trending = id === "trending";
      const forming = id === "forming";
      const section = element("section", "section-gap");
      section.id = id;
      section.tabIndex = -1;
      const heading = element("h2", "t-section-title", title);
      heading.id = `${id}-title`;
      section.setAttribute("aria-labelledby", heading.id);
      section.append(element("hr", forming ? "rule" : "rule-ink"));

      const stories = trending
        ? edition.trending
        : forming
          ? edition.forming
          : edition.sections[id].filter((story) => !trendingIds.has(story.id));
      if (stories.length === 0) {
        section.className = "section-gap empty-section";
        const row = element("div", "empty-section-row");
        row.append(heading, element("p", "t-meta", forming ? copy.formingSubtitle : copy.empty));
        section.append(row);
        return section;
      }

      section.append(heading);
      if (forming) section.append(element("p", "t-meta", copy.formingSubtitle));

      const [lead, ...supporting] = stories;
      if (!forming && lead !== undefined) {
        section.append(renderCard(lead, now, trending ? "trending-lead" : "section-lead"));
      }
      const rest = forming ? stories : supporting;
      if (rest.length > 0) {
        if (!forming) section.append(element("hr", "rule"));
        const columns = element("div", "columns");
        for (const story of rest)
          columns.append(renderCard(story, now, trending ? "trending" : "standard"));
        section.append(columns);
      }
      return section;
    });
}
