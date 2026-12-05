import { copy, footerStats } from "../content";
import { routeHash } from "../router";
import { formatIstDate, formatIstTime12, formatIstWeekday } from "../time";
import type { Edition, EditionStats } from "../types";
import { element, fragmentLink } from "./dom";

export function renderMasthead(
  edition: Edition | null,
  nextRelease: number | null,
  past = false,
  dark = false,
): HTMLElement {
  const header = element("header", "page");
  const masthead = element("div", "masthead");
  const controls = element("div", "masthead-controls");
  // T-M3-07 enables the Settings sheet and theme switch.
  for (const text of [copy.settings, dark ? copy.light : copy.dark]) {
    const button = element("button", "t-ui", text);
    button.type = "button";
    button.disabled = true;
    controls.append(button);
  }
  masthead.append(controls, element("h1", "t-nameplate", copy.name));

  if (edition !== null) {
    // TODO(T-M3-12): add daily and weekly labels when the edition contract provides those kinds.
    const label = past ? copy.past : copy[edition.kind];
    const released = Date.parse(edition.release_at);
    const line = element("p", "edition-line t-meta");
    const time = element(
      "time",
      "",
      `${formatIstWeekday(released)}, ${formatIstDate(released)}${copy.separator}${formatIstTime12(released)} IST`,
    );
    time.dateTime = edition.release_at;
    line.append(label, copy.separator, time);
    masthead.append(line);

    const next = element("p", "t-meta");
    if (past) {
      next.append(fragmentLink(routeHash({ name: "front" }), "", copy.todaysEdition));
    } else if (nextRelease !== null) {
      const release = element("time", "", `${formatIstTime12(nextRelease)} IST`);
      release.dateTime = new Date(nextRelease).toISOString();
      next.append(copy.nextEdition, release);
    }
    masthead.append(next);
  }

  header.append(masthead, element("hr", "rule-ink"));
  return header;
}

export function renderFooter(stats?: EditionStats): HTMLElement {
  const footer = element("footer", "page t-meta");
  const body = element("div", "footer section-gap");
  body.append(element("hr", "rule"));
  if (stats !== undefined) body.append(element("p", "", footerStats(stats)));
  const links = element("p");
  links.append(
    fragmentLink(routeHash({ name: "about" }), "", copy.about),
    copy.separator,
    fragmentLink(routeHash({ name: "editions" }), "", copy.archive),
    copy.separator,
    fragmentLink(routeHash({ name: "legal" }), "", copy.legal),
  );
  body.append(links, element("p", "", copy.privacy));
  footer.append(body);
  return footer;
}
