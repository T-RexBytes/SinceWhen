import { formatStoryTime } from "../time";

export function element<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className = "",
  text = "",
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

/** Internal navigation only. Validate before setting the link's URL. */
export function fragmentLink(hash: string, className = "", text = ""): HTMLAnchorElement {
  if (!/^#(?:[\w-]+|\/(?:[\w-]+(?:\/[\w-]+)?)?)$/.test(hash)) {
    throw new Error("Expected an internal fragment");
  }
  const link = element("a", className, text);
  // eslint-disable-next-line no-restricted-syntax -- the fragment above cannot load another URL.
  link.href = hash;
  return link;
}

/** An external source title stays readable when its URL cannot be used. */
export function sourceLink(href: string, text: string): HTMLElement {
  let url: URL;
  try {
    url = new URL(href);
  } catch {
    return element("span", "", text);
  }
  if (url.protocol !== "https:" || url.username !== "" || url.password !== "") {
    return element("span", "", text);
  }
  const link = element("a", "", text);
  // eslint-disable-next-line no-restricted-syntax -- only an absolute HTTPS URL reaches here.
  link.href = url.href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}
export function storyTime(date: string, className = ""): HTMLTimeElement {
  const time = element("time", className, formatStoryTime(Date.parse(date)));
  time.dateTime = date;
  return time;
}
