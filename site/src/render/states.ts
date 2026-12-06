import { stateCopy } from "../content";
import { routeHash } from "../router";
import { editionFrequency, formatIstDay } from "../time";
import type { Edition } from "../types";
import { element, fragmentLink } from "./dom";

export function renderLoading(): HTMLElement {
  const line = element("p", "state-line t-meta");
  line.setAttribute("role", "status");
  setTimeout(() => {
    if (line.isConnected) line.textContent = stateCopy.loading;
  }, 1000);
  return line;
}

export function renderDelayed(expectedKey: string, edition: Edition): HTMLElement {
  return element(
    "p",
    "edition-delay state-line t-meta",
    stateCopy.delayed(
      editionFrequency(expectedKey),
      editionFrequency(edition.key),
      formatIstDay(Date.parse(edition.release_at)),
    ),
  );
}

export function renderStoryGone(): HTMLElement {
  const state = element("div", "state-line");
  state.append(
    element("p", "t-body", stateCopy.storyGone),
    fragmentLink(routeHash({ name: "front" }), "state-action t-ui", stateCopy.front),
  );
  return state;
}

export function renderError(retry: () => void): HTMLElement {
  const state = element("div", "state-line");
  const message = element("p", "t-body", stateCopy.error);
  message.setAttribute("role", "alert");
  const button = element("button", "state-action t-ui", stateCopy.retry);
  button.type = "button";
  button.addEventListener("click", retry);
  state.append(message, button);
  return state;
}
