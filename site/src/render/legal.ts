import { copy, legalCopy } from "../content";
import { formatIstDate } from "../time";
import { element } from "./dom";

export function renderLegal(): HTMLElement {
  const article = element("article", "info-page reading-column");
  const updated = element("p", "t-meta", legalCopy.lastUpdated);
  const date = element("time", "", formatIstDate(Date.parse(legalCopy.updatedOn)));
  date.dateTime = legalCopy.updatedOn;
  updated.append(date);
  article.append(element("h1", "t-section-lead", copy.legal), updated);

  for (const [policy, ...topics] of legalCopy.policies) {
    const section = element("section", "info-section");
    section.append(element("h2", "t-section-title", policy));
    for (const [heading, ...blocks] of topics) {
      section.append(element("h3", "t-label", heading));
      for (const block of blocks) {
        if (typeof block === "string") {
          section.append(element("p", "t-body", block));
        } else {
          const list = element("ul", "t-body");
          list.append(...block.map((item) => element("li", "", item)));
          section.append(list);
        }
      }
    }
    article.append(section);
  }
  return article;
}
