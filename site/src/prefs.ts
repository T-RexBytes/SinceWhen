import { sectionLinks } from "./content";

export const preferenceKey = "sw.prefs";
export type ReaderSection = (typeof sectionLinks)[number]["id"];
export type Theme = "device" | "light" | "dark";
type Consent = "unanswered" | "allowed" | "declined";
type PreferenceStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export interface Preferences {
  readonly consent: Consent;
  readonly hidden: readonly ReaderSection[];
  readonly theme: Theme;
}

const defaults: Preferences = { consent: "unanswered", hidden: [], theme: "device" };

function isReaderSection(value: unknown): value is ReaderSection {
  return sectionLinks.some(({ id }) => id === value);
}

function readPreferences(storage: () => PreferenceStorage): Preferences {
  try {
    const raw = storage().getItem(preferenceKey);
    if (raw === null) return defaults;
    const record: unknown = JSON.parse(raw);
    if (typeof record !== "object" || record === null || !("v" in record) || record.v !== 1)
      return defaults;
    if (
      !("hidden" in record) ||
      !Array.isArray(record.hidden) ||
      !record.hidden.every(isReaderSection)
    )
      return defaults;
    if (!("theme" in record)) return defaults;
    const { theme, hidden } = record;
    if (theme !== "device" && theme !== "light" && theme !== "dark") return defaults;
    return { consent: "allowed", hidden: [...new Set(hidden)], theme };
  } catch {
    return defaults;
  }
}

export function createPreferences(storage: () => PreferenceStorage) {
  let state = readPreferences(storage);

  function save(): void {
    if (state.consent !== "allowed") return;
    const { hidden, theme } = state;
    try {
      storage().setItem(preferenceKey, JSON.stringify({ v: 1, hidden, theme }));
    } catch {
      // The same choices still work for the current page when storage is blocked.
    }
  }

  function remove(): void {
    try {
      storage().removeItem(preferenceKey);
    } catch {
      // Storage access can be blocked even after it previously worked.
    }
  }

  return {
    current: (): Preferences => state,
    setRemember(remember: boolean): void {
      if (!remember && state.consent === "allowed") remove();
      state = { ...state, consent: remember ? "allowed" : "declined" };
      save();
    },
    setTheme(theme: Theme): void {
      state = { ...state, theme };
      save();
    },
    setVisible(id: ReaderSection, visible: boolean): void {
      const wasVisible = !state.hidden.includes(id);
      if (visible === wasVisible) return;
      const hidden = visible
        ? state.hidden.filter((section) => section !== id)
        : [...state.hidden, id];
      state = { ...state, hidden };
      save();
    },
    clear: (): void => {
      remove();
      state = { ...defaults, consent: "declined" };
    },
  };
}
