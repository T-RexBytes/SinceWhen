import { copy, sectionNames } from "../content";
import { routeHash } from "../router";
import type { Story } from "../types";
import { element, fragmentLink, sourceLink, storyTime } from "./dom";
import { hasStoryText, outletNames, storyParagraphs } from "./story-text";

function renderOtherReports(story: Story): HTMLElement | null {
  const primary = story.sources.find(({ title }) => title === story.headline) ?? story.sources[0];
  if (primary === undefined) return null;
  const seen = new Set([primary.outlet]);
  const reports = story.sources.filter(({ outlet }) => {
    if (seen.has(outlet)) return false;
    seen.add(outlet);
    return true;
  });
  if (reports.length < 2) return null;

  const panel = element("section", "other-reports");
  const heading = element("h4", "t-section-title", copy.otherReports);
  heading.id = "other-reports-title";
  panel.setAttribute("aria-labelledby", heading.id);
  const list = element("ul", "other-reports-list");
  list.setAttribute("role", "list");
  for (const { outlet, title, url } of reports.slice(0, 4)) {
    const item = element("li");
    const citation = element("p", "report-headline");
    citation.append(sourceLink(url, title));
    item.append(element("p", "report-outlet t-meta", outlet), citation);
    list.append(item);
  }
  panel.append(heading, list);
  return panel;
}

export function renderCard(
  story: Story,
  variant: "front-lead" | "top" | "standard" | "rail" = "standard",
): HTMLElement {
  const forming = story.bar === "forming";
  const frontLead = variant === "front-lead";
  const rail = variant === "rail";
  const compact = rail || forming || (!frontLead && !hasStoryText(story));
  const card = element(
    "article",
    `story-card${frontLead ? " front-lead" : ""}${compact ? " compact-story" : ""}`,
  );
  const labels = [
    ...(frontLead || variant === "top"
      ? [element("span", "", sectionNames[story.section].name)]
      : []),
    ...(forming ? [element("span", "", copy.forming)] : []),
    ...(story.status === "update" ? [element("span", "update", copy.update)] : []),
    ...(!forming && story.facts.some((fact) => fact.label === "figures_differ")
      ? [element("span", "figures-differ", copy.figuresDiffer)]
      : []),
  ];
  if (labels.length > 0) {
    const line = element("p", "card-labels t-label");
    labels.forEach((label, index) => {
      if (index > 0) line.append(copy.separator);
      line.append(label);
    });
    card.append(line);
  }

  const size = frontLead ? "t-lead" : compact ? "t-brief" : "t-headline";
  const hasLongWord = /\S{30}/u.test(story.headline);
  const headline = element("h3", hasLongWord ? `${size} long-word` : size);
  headline.append(fragmentLink(routeHash({ name: "story", id: story.id }), "", story.headline));
  card.append(headline);

  const [first, ...rest] = rail ? [] : storyParagraphs(story);
  if (first !== undefined) {
    const body = element("div", "card-text");
    body.append(element("p", frontLead ? "opening" : "", first));
    if (rest.length > 0) {
      const continuation = element("div", frontLead ? "lead-continuation" : "card-continuation");
      continuation.append(...rest.map((text) => element("p", "", text)));
      body.append(continuation);
    }
    card.append(body);
  }

  const outlets = outletNames(story);
  const meta = element("p", "card-meta t-meta");
  if (rail) {
    meta.append(sectionNames[story.section].name);
    if (outlets !== "") meta.append(copy.separator);
  }
  if (outlets !== "") meta.append(element("span", "card-outlets", copy.from + outlets));
  if (!rail) {
    if (outlets !== "") meta.append(copy.separator);
    meta.append(storyTime(story.updated));
  }
  card.append(meta);
  if (frontLead) {
    const reports = renderOtherReports(story);
    if (reports !== null) card.append(reports);
  }
  return card;
}
