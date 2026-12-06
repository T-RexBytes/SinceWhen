// Boot: theme, data load, router (TRD §2). Built in M3.
// Stylesheets are imported here, never with @import, and Vite bundles them into one
// hashed CSS file (TRD §11.1, §11.5). Order matters: tokens first.
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/layout.css";
import "./styles/components.css";

import { copy } from "./content";
import { loadAll, loadEdition, retainedEditions, type Loaded } from "./data";
import { createRefresher } from "./refresh";
import { renderAbout } from "./render/about";
import { element, fragmentLink } from "./render/dom";
import { renderEditions } from "./render/editions";
import { renderLegal } from "./render/legal";
import {
  renderFooter,
  renderMasthead,
  renderSlimMasthead,
  updateNextRelease,
} from "./render/masthead";
import { followScroll, renderNav, setNavLocation } from "./render/nav";
import { renderEditionSections } from "./render/section";
import { renderDelayed, renderError, renderLoading, renderStoryGone } from "./render/states";
import { findEditionStory, renderStory } from "./render/story";
import { isFrontAnchor, routeTitle, startRouter, type Route } from "./router";
import { formatCardTime } from "./time";
import type { ArchiveEntry, Edition } from "./types";

function updateDelayLine(header: HTMLElement, loaded: Loaded): void {
  const existing = header.querySelector(".edition-delay");
  const expected = loaded.status?.state === "delayed" ? loaded.status.edition_expected : null;
  const edition = loaded.edition;
  if (
    typeof expected !== "string" ||
    edition === null ||
    expected === edition.key ||
    expected.slice(0, 10) < edition.date
  ) {
    existing?.remove();
    return;
  }
  const line = renderDelayed(expected, edition);
  if (existing === null) header.append(line);
  else if (existing.textContent !== line.textContent) existing.textContent = line.textContent;
}

async function boot(): Promise<void> {
  const app = document.getElementById("app");
  if (app === null) return;
  const fetcher = (input: string, init?: RequestInit): Promise<Response> => fetch(input, init);

  let route: Route = { name: "front" };
  let painted: Loaded | null = null;
  let settled = false;
  let restoreAnchor = false;
  let nav: HTMLElement | null = null;
  let sections: HTMLElement[] = [];
  let storyEdition: Edition | null = null;
  const archive = new Map<string, Edition | null | undefined>();

  const refresher = createRefresher(
    () => loadAll(fetcher),
    () => {
      const loaded = refresher.current();
      const wasSettled = settled;
      settled = true;
      if (wasSettled && loaded === painted) return;
      if (
        wasSettled &&
        route.name === "front" &&
        painted?.edition != null &&
        loaded !== null &&
        loaded.edition?.key === painted.edition.key
      ) {
        painted = loaded;
        const now = loaded.clock.now();
        const header = app.querySelector("header");
        if (header !== null) updateDelayLine(header, loaded);
        const next = app.querySelector<HTMLElement>(".next-edition");
        if (next !== null) updateNextRelease(next, now);
        for (const time of app.querySelectorAll<HTMLTimeElement>(".card-time time")) {
          const text = formatCardTime(Date.parse(time.dateTime), now);
          if (time.textContent !== text) time.textContent = text;
        }
      } else {
        paint();
      }
    },
  );

  function fetchArchive(entry: ArchiveEntry): void {
    archive.set(entry.key, undefined);
    void loadEdition(fetcher, entry)
      .catch(() => null)
      .then((edition) => {
        archive.set(entry.key, edition);
        if (route.name === "edition" && route.key === entry.key) paint();
      });
  }

  function retry(): void {
    if (route.name === "edition" && archive.get(route.key) === null) {
      archive.delete(route.key);
      paint();
    } else {
      settled = false;
      paint();
      void refresher.refresh();
    }
    app?.querySelector<HTMLElement>("#news")?.focus();
  }

  const paint = (): void => {
    const loaded = refresher.current();
    painted = loaded;
    const live = loaded?.edition ?? null;
    const now = loaded?.clock.now();
    const hadFocus = document.activeElement === app.querySelector("#news");
    const news = element("main", "page");
    news.id = "news";
    news.tabIndex = -1;
    const skip = fragmentLink("#news", "skip-link", copy.skip);
    skip.addEventListener("click", (event) => {
      event.preventDefault();
      news.focus({ preventScroll: true });
      news.scrollIntoView({ behavior: "instant" });
    });

    let header: HTMLElement;
    let stats = live?.stats;
    nav = null;
    sections = [];

    if (route.name === "front" || route.name === "edition") {
      const past = route.name === "edition";
      let edition = live;
      let pending = !settled;
      if (route.name === "edition") {
        const key = route.key;
        edition = live?.key === key ? live : null;
        const entry =
          loaded === null || now === undefined
            ? undefined
            : retainedEditions(loaded.index, now).find((candidate) => candidate.key === key);
        if (entry === undefined) edition = null;
        else if (edition === null) {
          if (!archive.has(key)) fetchArchive(entry);
          pending = archive.get(key) === undefined;
          edition = archive.get(key) ?? null;
        }
        storyEdition = edition;
      }

      const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
      header = renderMasthead(edition, now ?? null, past, dark);
      stats = edition?.stats;
      sections = edition !== null && now !== undefined ? renderEditionSections(edition, now) : [];
      nav = renderNav(
        window.location.hash,
        past
          ? (hash) => {
              document.getElementById(hash.slice(1))?.scrollIntoView({ behavior: "instant" });
              if (nav !== null) setNavLocation(nav, hash);
            }
          : undefined,
      );
      if (edition === null) news.append(pending ? renderLoading() : renderError(retry));
      else news.append(...sections);
      if (!past && loaded !== null) updateDelayLine(header, loaded);
    } else {
      header = renderSlimMasthead();
      if (route.name === "about") news.append(renderAbout(stats));
      else if (route.name === "legal") news.append(renderLegal());
      else if (route.name === "editions") {
        news.append(renderEditions(loaded?.index, now ?? 0));
      } else {
        const edition = storyEdition ?? live;
        const entry = edition === null ? undefined : findEditionStory(edition, route.id);
        stats = edition?.stats;
        if (entry !== undefined) {
          news.append(renderStory(entry.story, entry.next));
          document.title = entry.story.headline;
        } else {
          header = renderSlimMasthead(true);
          document.title = routeTitle(route);
          news.append(
            edition !== null ? renderStoryGone() : settled ? renderError(retry) : renderLoading(),
          );
        }
      }
    }

    app.replaceChildren(skip, header, ...(nav === null ? [] : [nav]), news, renderFooter(stats));
    if (hadFocus) news.focus({ preventScroll: true });
    if (restoreAnchor && sections.length > 0) {
      document
        .getElementById(window.location.hash.slice(1))
        ?.scrollIntoView({ behavior: "instant" });
      restoreAnchor = false;
    }
  };
  startRouter(window, (r) => {
    restoreAnchor = r.name === "front" && isFrontAnchor(window.location.hash);
    if (restoreAnchor && route.name === "front" && nav !== null) {
      setNavLocation(nav, window.location.hash);
      restoreAnchor = sections.length === 0;
      return;
    }
    if (r.name !== "story") storyEdition = null;
    route = r;
    paint();
    if (r.name !== "front") window.scrollTo({ top: 0, behavior: "instant" });
  });
  window.addEventListener(
    "scroll",
    () => {
      if (nav !== null) followScroll(nav, sections);
    },
    { passive: true },
  );
  await refresher.refresh();
}

void boot();
