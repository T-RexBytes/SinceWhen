// Boot: theme, data load, router (TRD §2). Built in M3.
// Stylesheets are imported here, never with @import, and Vite bundles them into one
// hashed CSS file (TRD §11.1, §11.5). Order matters: tokens first.
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/layout.css";
import "./styles/components.css";

import { copy } from "./content";
import { loadAll, type Loaded } from "./data";
import { createRefresher } from "./refresh";
import { element, fragmentLink } from "./render/dom";
import {
  renderFooter,
  renderMasthead,
  renderSlimMasthead,
  updateNextRelease,
} from "./render/masthead";
import { followScroll, renderNav, setNavLocation } from "./render/nav";
import { renderEditionSections } from "./render/section";
import { findEditionStory, renderStory } from "./render/story";
import { isFrontAnchor, routeTitle, startRouter, type Route } from "./router";
import { formatCardTime } from "./time";

async function boot(): Promise<void> {
  const app = document.getElementById("app");
  if (app === null) return;
  const fetcher = (input: string, init?: RequestInit): Promise<Response> => fetch(input, init);

  let route: Route = { name: "front" };
  let painted: Loaded | null = null;
  let restoreAnchor = false;
  let nav: HTMLElement | null = null;
  let sections: HTMLElement[] = [];
  const refresher = createRefresher(
    () => loadAll(fetcher),
    () => {
      const loaded = refresher.current();
      if (loaded === painted) return;
      if (painted !== null && loaded !== null && loaded.edition?.key === painted.edition?.key) {
        painted = loaded;
        const now = loaded.clock.now();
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
  const paint = (): void => {
    const loaded = refresher.current();
    painted = loaded;
    const edition = loaded?.edition ?? null;
    const news = element("main", "page");
    news.id = "news";
    news.tabIndex = -1;
    const skip = fragmentLink("#news", "skip-link", copy.skip);
    skip.addEventListener("click", (event) => {
      event.preventDefault();
      news.focus({ preventScroll: true });
      news.scrollIntoView({ behavior: "instant" });
    });

    if (route.name === "front") {
      const now = loaded?.clock.now();
      const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
      sections = edition !== null && now !== undefined ? renderEditionSections(edition, now) : [];
      nav = renderNav(window.location.hash);
      news.append(...sections);
      app.replaceChildren(
        skip,
        renderMasthead(edition, now ?? null, false, dark),
        nav,
        news,
        renderFooter(edition?.stats),
      );
      if (restoreAnchor && edition !== null) {
        document
          .getElementById(window.location.hash.slice(1))
          ?.scrollIntoView({ behavior: "instant" });
        restoreAnchor = false;
      }
    } else {
      nav = null;
      sections = [];
      if (route.name === "story" && edition !== null) {
        const entry = findEditionStory(edition, route.id);
        if (entry !== undefined) {
          news.append(renderStory(entry.story, entry.next));
          document.title = entry.story.headline;
          app.replaceChildren(skip, renderSlimMasthead(), news, renderFooter(edition.stats));
          return;
        }
        document.title = routeTitle(route);
      }
      // The other route renderers are built in later tasks.
      news.textContent = `${route.name} | ${edition?.key ?? "no edition"}`;
      app.replaceChildren(skip, news, renderFooter(edition?.stats));
    }
  };
  startRouter(window, (r) => {
    restoreAnchor = r.name === "front" && isFrontAnchor(window.location.hash);
    if (restoreAnchor && nav !== null) {
      setNavLocation(nav, window.location.hash);
      restoreAnchor = sections.length === 0;
      return;
    }
    route = r;
    paint();
    if (r.name === "story") window.scrollTo({ top: 0, behavior: "instant" });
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
