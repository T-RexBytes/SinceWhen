import { copy, sectionNames } from "../content";
import { routeHash } from "../router";
import { formatCardTime, formatIstDate, formatIstTime12 } from "../time";
import type { Story } from "../types";
import { element, fragmentLink } from "./dom";

const headlineStyles = {
  "trending-lead": "t-lead",
  trending: "t-headline",
  "section-lead": "t-section-lead",
  standard: "t-headline",
};

export function renderCard(
  story: Story,
  now: number,
  variant: keyof typeof headlineStyles = "standard",
): HTMLElement {
  const forming = story.bar === "forming";
  const card = element("article", "story-card");
  const link = fragmentLink(routeHash({ name: "story", id: story.id }));
  const headline = element("h3", headlineStyles[variant], story.headline);
  headline.id = `headline-${story.id}`;
  link.setAttribute("aria-labelledby", headline.id);

  const row = element("div", "card-meta");
  const labels = element("p", "t-label");
  labels.append(
    element("span", forming ? "" : story.status, forming ? copy.forming : copy[story.status]),
  );
  if (!forming && story.facts.some((fact) => fact.label === "figures_differ")) {
    labels.append(copy.separator, element("span", "figures-differ", copy.figuresDiffer));
  }
  if (variant === "trending" || variant === "trending-lead") {
    labels.append(copy.separator, sectionNames[story.section].title);
  }

  const updated = Date.parse(story.updated);
  const time = element("time", "", formatCardTime(updated, now));
  time.dateTime = story.updated;
  time.title = `${formatIstDate(updated)}, ${formatIstTime12(updated)} IST`;
  const disclosure = element("details", "card-time");
  const summary = element("summary");
  summary.append(time);
  summary.addEventListener("contextmenu", (event) => {
    event.preventDefault();
    disclosure.open = true;
  });
  disclosure.append(summary, element("span", "", time.title));
  const meta = element("div", "t-meta");
  meta.append(copy.sources(story.independent_count), copy.separator, disclosure);
  row.append(labels, meta);

  link.append(headline);
  if (story.bullets.length > 0) {
    const lead = variant === "trending-lead" || variant === "section-lead";
    const bullets = element("ul", lead ? "t-bullet measure" : "t-bullet");
    for (const bullet of story.bullets) bullets.append(element("li", "", bullet));
    link.append(bullets);
  }
  card.append(row, link);
  return card;
}
