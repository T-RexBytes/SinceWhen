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
