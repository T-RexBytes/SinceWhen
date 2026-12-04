// Boot: theme, data load, router (TRD §2). Built in M3.
// Stylesheets are imported here, never with @import, and Vite bundles them into one
// hashed CSS file (TRD §11.1, §11.5). Order matters: tokens first.
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/layout.css";
import "./styles/components.css";

import { loadAll, nextReleaseMs, type Loaded } from "./data";
import { startRouter, type Route } from "./router";

// Placeholder rendering (visual pages are later tasks): text only, via textContent.
function describe(route: Route, loaded: Loaded | null): string {
  const edition = loaded?.edition?.key ?? "no edition";
  return `${route.name} | ${edition}`;
}

async function boot(): Promise<void> {
  const app = document.getElementById("app");
  if (app === null) return;
  const fetcher = (input: string, init?: RequestInit): Promise<Response> => fetch(input, init);

  let loaded: Loaded | null = null;
  let route: Route = { name: "front" };
  const paint = (): void => {
    app.textContent = describe(route, loaded);
  };
  const getRoute = startRouter(window, (r) => {
    route = r;
    paint();
  });

  const refresh = async (): Promise<void> => {
    try {
      loaded = await loadAll(fetcher);
    } catch {
      loaded = null;
    }
    paint();
    // Step 5: swap in place at the next release_at; no reload, no animation.
    if (loaded !== null) {
      const next = nextReleaseMs(loaded.index, loaded.clock.now());
      if (next !== null) {
        const delay = Math.max(0, next - loaded.clock.now());
        window.setTimeout(() => void refresh(), delay);
      }
    }
    route = getRoute();
  };
  await refresh();
}

void boot();
