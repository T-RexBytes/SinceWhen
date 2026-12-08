import { copy, sectionLinks } from "../content";
import { element, fragmentLink } from "./dom";

export function renderNav(
  visible: readonly string[],
  tools: HTMLElement,
  hash = "",
  onJump?: (hash: string) => void,
): HTMLElement {
  const nav = element(visible.length > 0 ? "nav" : "div", "section-nav page t-ui");
  if (visible.length === 0) {
    nav.append(tools);
    return nav;
  }
  nav.setAttribute("aria-label", copy.navLabel);
  const links = element("div", "section-links");
  for (const section of sectionLinks) {
    if (!visible.includes(section.id)) continue;
    const link = fragmentLink(`#${section.id}`, "", section.nav);
    if (onJump !== undefined) {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        onJump(link.hash);
      });
    }
    links.append(link);
  }
  const hint = element("span", "section-scroll-hint t-meta", copy.scrollSections);
  hint.hidden = true;
  hint.setAttribute("aria-hidden", "true");
  const menu = element("div", "section-menu");
  menu.append(links, hint);
  nav.append(menu, tools);
  setNavLocation(nav, visible.some((id) => `#${id}` === hash) ? hash : `#${visible[0] ?? ""}`);
  return nav;
}

export function updateNavLayout(nav: HTMLElement, app: HTMLElement): void {
  const links = nav.querySelector<HTMLElement>(".section-links");
  const hint = nav.querySelector<HTMLElement>(".section-scroll-hint");
  if (links !== null && hint !== null) hint.hidden = links.scrollWidth <= links.clientWidth;
  app.style.setProperty("--nav-height", `${String(nav.offsetHeight)}px`);
}

export function setNavLocation(nav: HTMLElement, hash: string): void {
  for (const link of nav.querySelectorAll("a")) {
    if (link.hash === hash && hash.length > 1 && !hash.startsWith("#/"))
      link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
}

export function followScroll(nav: HTMLElement, sections: HTMLElement[]): void {
  const first = sections[0];
  if (first === undefined) return;
  if (window.scrollY <= 0) {
    setNavLocation(nav, `#${first.id}`);
    return;
  }
  const offset = nav.getBoundingClientRect().bottom + 16;
  let active = first;
  for (const section of sections) {
    if (section.getBoundingClientRect().top > offset + 1) break;
    active = section;
  }
  setNavLocation(nav, `#${active.id}`);
}
