import { copy, sectionLinks } from "../content";
import type { ReaderSection } from "../prefs";
import { element, fragmentLink } from "./dom";

export function renderNav(
  hash = "",
  onJump?: (hash: string) => void,
  hidden: readonly ReaderSection[] = [],
): HTMLElement {
  const nav = element("nav", "section-nav page t-ui");
  nav.setAttribute("aria-label", copy.navLabel);
  for (const section of sectionLinks) {
    if (hidden.includes(section.id)) continue;
    const link = fragmentLink(`#${section.id}`, "", section.nav);
    if (onJump !== undefined) {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        onJump(link.hash);
      });
    }
    nav.append(link);
  }
  setNavLocation(nav, hash);
  return nav;
}

export function setNavLocation(nav: HTMLElement, hash: string): void {
  for (const link of nav.querySelectorAll("a")) {
    if (link.hash === hash) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
}

export function followScroll(nav: HTMLElement, sections: HTMLElement[]): void {
  const first = sections[0];
  if (first === undefined) return;
  const last = sections.at(-1);
  if (
    last !== undefined &&
    window.scrollY > 0 &&
    Math.ceil(window.scrollY + window.innerHeight) >= document.documentElement.scrollHeight
  ) {
    setNavLocation(nav, `#${last.id}`);
    return;
  }
  const offset = Number.parseFloat(getComputedStyle(first).scrollMarginTop);
  let active: HTMLElement | undefined;
  for (const section of sections) {
    if (section.getBoundingClientRect().top > offset + 1) break;
    active = section;
  }
  setNavLocation(nav, active === undefined ? "" : `#${active.id}`);
}
