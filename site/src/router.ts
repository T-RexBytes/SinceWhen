// Hash routes (TRD §11.2): #/ · #/story/<id> · #/editions · #/edition/<key> · #/about · #/legal.
// Unknown routes go to the front page.
import { copy, sectionLinks } from "./content";
import { isEditionKey } from "./time";

export type Route =
  | { name: "front" }
  | { name: "story"; id: string }
  | { name: "editions" }
  | { name: "edition"; key: string }
  | { name: "about" }
  | { name: "legal" };

const ID = /^[A-Za-z0-9_-]+$/;

/** In-page targets share the URL fragment with the router. */
export function isFrontAnchor(hash: string): boolean {
  return hash === "#news" || sectionLinks.some(({ id }) => hash === `#${id}`);
}

/** Parses a `location.hash` value. Anything unknown (or malformed) is the front page. */
export function parseRoute(hash: string): Route {
  const path = hash.startsWith("#") ? hash.slice(1) : hash;
  const parts = path.split("/").filter((p) => p !== "");
  const [head, arg, ...rest] = parts;
  if (head === undefined) return { name: "front" };
  if (rest.length > 0) return { name: "front" };
  if (arg === undefined) {
    if (head === "editions") return { name: "editions" };
    if (head === "about") return { name: "about" };
    if (head === "legal") return { name: "legal" };
    return { name: "front" };
  }
  if (!ID.test(arg)) return { name: "front" };
  if (head === "story") return { name: "story", id: arg };
  if (head === "edition" && isEditionKey(arg)) return { name: "edition", key: arg };
  return { name: "front" };
}

/** The canonical hash for a route. */
export function routeHash(route: Route): string {
  switch (route.name) {
    case "front":
      return "#/";
    case "story":
      return `#/story/${route.id}`;
    case "editions":
      return "#/editions";
    case "edition":
      return `#/edition/${route.key}`;
    case "about":
      return "#/about";
    case "legal":
      return "#/legal";
  }
}

/** Document title for a route. */
export function routeTitle(route: Route): string {
  switch (route.name) {
    case "front":
      return copy.name;
    case "story":
      return `Story | ${copy.name}`;
    case "editions":
      return `${copy.archive} | ${copy.name}`;
    case "edition":
      return `Edition ${route.key} | ${copy.name}`;
    case "about":
      return `${copy.about} | ${copy.name}`;
    case "legal":
      return `Disclaimer and Privacy | ${copy.name}`;
  }
}

/** Minimal slice of `Window` the router uses, so tests can fake it. */
export interface RouterHost {
  location: { hash: string };
  history: { replaceState(data: unknown, unused: string, url: string): void };
  document: { title: string };
  addEventListener(type: "hashchange", listener: () => void): void;
}

/**
 * Starts routing: calls `onRoute` now and on every hash change, sets the title, and rewrites
 * an unknown hash to `#/`. Returns the current route getter.
 */
export function startRouter(host: RouterHost, onRoute: (route: Route) => void): () => Route {
  let current: Route = parseRoute(host.location.hash);
  const apply = (): void => {
    current = parseRoute(host.location.hash);
    // Unknown routes are normalised in place: replaceState (no new history entry, so the
    // back button isn't trapped) and a direct render. Known routes keep the reader's address.
    const canonical = routeHash(current);
    if (
      current.name === "front" &&
      host.location.hash !== "" &&
      host.location.hash !== canonical &&
      !isFrontAnchor(host.location.hash)
    ) {
      host.history.replaceState(null, "", canonical);
    }
    host.document.title = routeTitle(current);
    onRoute(current);
  };
  host.addEventListener("hashchange", apply);
  apply();
  return () => current;
}
