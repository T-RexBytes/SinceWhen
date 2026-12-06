import { aboutCopy, aboutStats, copy } from "../content";
import { routeHash } from "../router";
import type { EditionStats } from "../types";
import { element, fragmentLink, sourceLink } from "./dom";

function subsection(title: string, ...paragraphs: HTMLElement[]): HTMLElement {
  const section = element("section", "info-section");
  section.append(element("h2", "t-section-title", title), ...paragraphs);
  return section;
}

export function renderAbout(stats?: EditionStats): HTMLElement {
  const article = element("article", "info-page reading-column");
  article.append(element("h1", "t-section-lead", copy.about));
  for (const [heading, ...paragraphs] of aboutCopy.sections) {
    article.append(subsection(heading, ...paragraphs.map((text) => element("p", "t-body", text))));
  }
  if (stats !== undefined) {
    article.append(subsection(aboutCopy.thisEdition, element("p", "t-body", aboutStats(stats))));
  }

  const privacy = element("p", "t-body", aboutCopy.privacyBeforeLink);
  privacy.append(fragmentLink(routeHash({ name: "legal" }), "", copy.legal), ".");
  const repository = element("p", "t-body", aboutCopy.openSourceBeforeLink);
  repository.append(sourceLink(`https://${aboutCopy.repository}`, aboutCopy.repository));
  article.append(
    subsection(aboutCopy.privacy, privacy),
    subsection(aboutCopy.openSource, repository),
  );
  return article;
}
