/* global document, localStorage */

// A classic head script applies consented preferences before the page can paint.
// Keep the stored record checks in sync with src/prefs.ts.
try {
  const prefs = JSON.parse(localStorage.getItem("sw.prefs"));
  if (
    prefs?.v === 1 &&
    (prefs.theme === "light" || prefs.theme === "dark") &&
    Array.isArray(prefs.hidden)
  ) {
    document.documentElement.dataset.theme = prefs.theme;
  }
} catch {
  // With unreadable storage, the stylesheet follows the device.
}
