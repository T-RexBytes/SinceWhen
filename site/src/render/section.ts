import { copy, sectionLinks } from "../content";
import type { ReaderSection } from "../prefs";
import type { Edition, Story } from "../types";
import { renderCard } from "./card";
import { element } from "./dom";
import { hasStoryText } from "./story-text";

const briefLimit = 7;

export function renderEditionSections(
  edition: Edition,
  hidden: readonly ReaderSection[] = [],
): HTMLElement[] {
  const seen = new Set<string>();
  const groups = sectionLinks
    .map(({ id, title }) => {
      const stories =
        id === "trending"
          ? edition.trending
          : id === "forming"
            ? edition.forming
            : edition.sections[id];
      const unique = stories.filter(({ id: storyId }) => {
        if (seen.has(storyId)) return false;
        seen.add(storyId);
        return true;
      });
      return { id, title, stories: unique };
    })
    .filter(({ id }) => !hidden.includes(id));

  const feature = groups.find(({ id, stories }) => id !== "forming" && stories.length > 0);
  const top = feature?.id === "trending";
  const featureLead = (top ? feature.stories.find(hasStoryText) : undefined) ?? feature?.stories[0];
  const briefs = groups
    .filter(({ id }) => id !== "forming")
    .flatMap(({ stories }) => stories)
    .filter((story) => story !== featureLead && !hasStoryText(story))
    .slice(0, briefLimit);
  const inBrief = new Set(briefs);

  return groups.flatMap((group) => {
    const { id, title } = group;
    const trending = id === "trending";
    const forming = id === "forming";
    const stories = group.stories.filter((story) => !inBrief.has(story));
    const unreachable =
      !trending &&
      !forming &&
      group.stories.length === 0 &&
      edition.sections_unreachable.includes(id);
    if (stories.length === 0 && !unreachable) return [];

    const section = element(
      "section",
      `section-gap${unreachable ? " empty-section" : ""}${trending ? " top-stories" : ""}`,
    );
    section.id = id;
    section.tabIndex = -1;
    const heading = element("h2", trending ? "visually-hidden" : "t-section-title", title);
    heading.id = `${id}-title`;
    section.setAttribute("aria-labelledby", heading.id);
    section.append(heading);
    if (unreachable) {
      section.append(element("p", "t-meta", copy.empty));
      return [section];
    }
    if (forming) {
      section.append(element("p", "t-meta", copy.formingSubtitle));
      section.append(renderColumns(stories));
      return [section];
    }

    const lead = group === feature ? featureLead : stories[0];
    if (lead === undefined) return [];
    const running = stories.filter((story) => story !== lead);
    const hasRail = group === feature && briefs.length > 0;
    const leadCard = renderCard(lead, trending ? "front-lead" : "standard");
    if (trending || hasRail) {
      const row = element("div", hasRail ? "lead-row with-briefs" : "lead-row");
      row.append(leadCard);
      if (hasRail) row.append(renderBriefRail(briefs));
      section.append(row);
      if (running.length > 0) section.append(renderColumns(running, trending));
    } else {
      const [companion, ...rest] = running;
      const row = element(
        "div",
        companion === undefined ? "section-stories" : "section-stories with-support",
      );
      row.append(leadCard);
      if (companion !== undefined) row.append(renderCard(companion));
      section.append(row);
      if (rest.length > 0) section.append(renderColumns(rest));
    }
    return [section];
  });
}

function renderColumns(stories: Story[], top = false): HTMLElement {
  const columns = element("div", top ? "columns top-columns" : "columns");
  columns.append(...stories.map((story) => renderCard(story, top ? "top" : "standard")));
  return columns;
}

function renderBriefRail(stories: Story[]): HTMLElement {
  const rail = element("aside", "brief-rail");
  const heading = element("h2", "t-section-title", copy.inBrief);
  heading.id = "brief-title";
  rail.setAttribute("aria-labelledby", heading.id);
  rail.append(heading, ...stories.map((story) => renderCard(story, "rail")));
  return rail;
}
