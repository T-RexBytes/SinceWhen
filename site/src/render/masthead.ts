import { copy, footerStats } from "../content";
import { routeHash } from "../router";
import { formatIstDate, formatIstWeekday, formatStoryTime, nextScheduledRelease } from "../time";
import type { Edition, EditionStats } from "../types";
import { element, fragmentLink } from "./dom";

interface MastheadActions {
  settings: () => void;
  toggleTheme: () => void;
}

export function renderSlimMasthead(isPageHeading = false): HTMLElement {
  const header = element("header", "page");
  header.append(
    element(isPageHeading ? "h1" : "p", "masthead masthead-slim t-nameplate", copy.name),
    element("hr", "rule-double"),
  );
  return header;
}

export function renderMasthead(edition: Edition | null, past = false): HTMLElement {
  const header = element("header", "page");
  const masthead = element("div", "masthead");
  if (edition !== null) {
    const released = Date.parse(edition.release_at);
    const line = element("p", "edition-line t-meta");
    const time = element("time", "", `${formatIstWeekday(released)}, ${formatIstDate(released)}`);
    time.dateTime = edition.release_at;
    const imprint = element("span", "edition-imprint");
    imprint.append(element("span", "", copy[edition.kind]), element("span", "", copy.free));
    line.append(element("span", "motto", copy.motto), time, imprint);
    masthead.append(line);
  } else {
    masthead.append(element("p", "motto t-meta", copy.motto));
  }
  masthead.append(element("h1", "t-nameplate", copy.name));
  if (edition !== null && past) {
    const archive = element("p", "masthead-archive t-meta");
    archive.append(
      copy.past,
      copy.separator,
      fragmentLink(routeHash({ name: "front" }), "", copy.todaysEdition),
    );
    masthead.append(archive);
  }
  header.append(masthead, element("hr", "rule-double"));
  return header;
}

export function renderReaderTools(dark: boolean, actions: MastheadActions): HTMLElement {
  const controls = element("div", "reader-tools t-ui");
  const settings = element("button", "t-ui settings-toggle", copy.settings);
  settings.type = "button";
  settings.setAttribute("aria-haspopup", "dialog");
  const theme = element("button", "t-ui theme-toggle", themeSwitchLabel(dark));
  theme.type = "button";
  settings.addEventListener("click", actions.settings);
  theme.addEventListener("click", actions.toggleTheme);
  controls.append(settings, theme, fragmentLink(routeHash({ name: "about" }), "", copy.aboutShort));
  return controls;
}

export function themeSwitchLabel(dark: boolean): string {
  return dark ? copy.light : copy.dark;
}

export function updateNextRelease(line: HTMLElement, now: number): void {
  const next = nextScheduledRelease(now);
  const prefix =
    formatIstDate(now) === formatIstDate(next) ? copy.nextEditionToday : copy.nextEditionTomorrow;
  const text = formatStoryTime(next);
  const dateTime = new Date(next).toISOString();
  if (line.querySelector("time")?.dateTime === dateTime && line.textContent === prefix + text)
    return;

  const release = element("time", "", text);
  release.dateTime = dateTime;
  line.textContent = prefix;
  line.append(release);
}

export function renderFooter(stats?: EditionStats, now?: number): HTMLElement {
  const footer = element("footer", "page t-meta");
  const body = element("div", "footer section-gap");
  body.append(element("hr", "rule"));
  if (now !== undefined) {
    const next = element("p", "next-edition");
    updateNextRelease(next, now);
    body.append(next);
  }
  if (stats !== undefined) body.append(element("p", "", footerStats(stats)));
  const links = element("p");
  links.append(
    fragmentLink(routeHash({ name: "about" }), "", copy.about),
    copy.separator,
    fragmentLink(routeHash({ name: "editions" }), "", copy.archive),
    copy.separator,
    fragmentLink(routeHash({ name: "legal" }), "", copy.legal),
  );
  body.append(links, element("p", "", copy.privacy), element("p", "", copy.originals));
  footer.append(body);
  return footer;
}
