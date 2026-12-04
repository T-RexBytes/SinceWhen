// Boot: theme, data load, router (TRD §2). Built in M3.
// Stylesheets are imported here, never with @import, and Vite bundles them into one
// hashed CSS file (TRD §11.1, §11.5). Order matters: tokens first.
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/layout.css";
import "./styles/components.css";

import { loadAll, type Loaded } from "./data";
import { createRefresher } from "./refresh";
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

  let route: Route = { name: "front" };
  const refresher = createRefresher(
    () => loadAll(fetcher),
    () => {
      paint();
    },
  );
  const paint = (): void => {
    app.textContent = describe(route, refresher.current());
  };
  startRouter(window, (r) => {
    route = r;
    paint();
  });
  await refresher.refresh();
}

void boot();
