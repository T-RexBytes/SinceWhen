// Hash routes (TRD §11.2): #/ · #/story/<id> · #/editions · #/edition/<key> · #/about · #/legal.
// Unknown routes go to the front page.

export type Route =
  | { name: "front" }
  | { name: "story"; id: string }
  | { name: "editions" }
  | { name: "edition"; key: string }
  | { name: "about" }
  | { name: "legal" };

const SITE = "Since When";
const ID = /^[A-Za-z0-9_-]+$/;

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
  if (head === "edition") return { name: "edition", key: arg };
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
      return SITE;
    case "story":
      return `Story | ${SITE}`;
    case "editions":
      return `Past editions | ${SITE}`;
    case "edition":
      return `Edition ${route.key} | ${SITE}`;
    case "about":
      return `How this paper is made | ${SITE}`;
    case "legal":
      return `Disclaimer and Privacy | ${SITE}`;
  }
}

/** Minimal slice of `Window` the router uses, so tests can fake it. */
export interface RouterHost {
  location: { hash: string };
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
    const canonical = routeHash(current);
    // Only normalise unknown routes; known ones keep the reader's address untouched.
    if (current.name === "front" && host.location.hash !== "" && host.location.hash !== canonical) {
      host.location.hash = canonical;
      return; // the resulting hashchange re-enters apply()
    }
    host.document.title = routeTitle(current);
    onRoute(current);
  };
  host.addEventListener("hashchange", apply);
  apply();
  return () => current;
}
