import { archiveCopy, copy } from "../content";
import { retainedEditions } from "../data";
import { routeHash } from "../router";
import {
  editionFrequency,
  formatIstDate,
  formatIstDay,
  formatIstTime12,
  formatIstWeekday,
} from "../time";
import type { ArchiveIndex } from "../types";
import { element, fragmentLink } from "./dom";

export function renderEditions(index: ArchiveIndex | undefined, now: number): HTMLElement {
  const page = element("div", "info-page");
  page.append(element("h1", "t-section-lead", copy.archive));

  let currentDay = "";
  let list: HTMLUListElement | undefined;
  for (const entry of index === undefined ? [] : retainedEditions(index, now)) {
    const release = Date.parse(entry.release_at);
    const day = formatIstDate(release);
    if (list === undefined || day !== currentDay) {
      list = element("ul", "archive-day");
      list.setAttribute("role", "list");
      page.append(list);
      currentDay = day;
    }
    const row = element("li");
    const link = fragmentLink(routeHash({ name: "edition", key: entry.key }));
    const time = element("time", "", formatIstTime12(release));
    time.dateTime = entry.release_at;
    link.append(
      archiveCopy.date(formatIstWeekday(release), formatIstDay(release)),
      archiveCopy.kinds[editionFrequency(entry.key)],
      copy.separator,
      time,
      copy.separator,
      archiveCopy.count(entry.printed),
    );
    row.append(link);
    list.append(row);
  }

  page.append(element("p", "t-meta archive-note", archiveCopy.note));
  return page;
}
