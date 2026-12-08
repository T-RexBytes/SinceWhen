import { describe, expect, it, vi } from "vitest";
import { createPreferences, preferenceKey } from "../src/prefs";

function memoryStorage(raw?: string) {
  const values = new Map(raw === undefined ? [] : [[preferenceKey, raw]]);
  const storage = {
    getItem: vi.fn((key: string) => values.get(key) ?? null),
    setItem: vi.fn((key: string, value: string) => values.set(key, value)),
    removeItem: vi.fn((key: string) => values.delete(key)),
  };
  return { values, storage, prefs: createPreferences(() => storage) };
}

describe("device preferences", () => {
  it("keeps changes in memory until consent and stores one versioned record", () => {
    const { prefs, storage, values } = memoryStorage();
    prefs.setVisible("trending", false);
    prefs.setTheme("dark");
    prefs.setRemember(false);
    expect(prefs.current()).toEqual({ consent: "declined", hidden: ["trending"], theme: "dark" });
    expect(storage.setItem).not.toHaveBeenCalled();
    expect(storage.removeItem).not.toHaveBeenCalled();
    prefs.setRemember(true);
    expect([...values]).toEqual([[preferenceKey, '{"v":1,"hidden":["trending"],"theme":"dark"}']]);
    expect(memoryStorage(values.get(preferenceKey)).prefs.current()).toEqual(prefs.current());
    prefs.setVisible("trending", true);
    expect(values.get(preferenceKey)).toBe('{"v":1,"hidden":[],"theme":"dark"}');
  });

  it("removes the record on revocation and restores defaults on clear", () => {
    const { prefs, values } = memoryStorage('{"v":1,"hidden":["forming"],"theme":"light"}');
    prefs.setRemember(false);
    expect(values.size).toBe(0);
    expect(prefs.current()).toEqual({ consent: "declined", hidden: ["forming"], theme: "light" });
    prefs.setRemember(true);
    prefs.clear();
    expect(values.size).toBe(0);
    expect(prefs.current()).toEqual({ consent: "declined", hidden: [], theme: "device" });
  });

  it.each([
    "{",
    "null",
    '{"v":2,"hidden":[],"theme":"light"}',
    '{"v":1,"hidden":null,"theme":"dark"}',
    '{"v":1,"hidden":["tech"],"theme":"invalid"}',
  ])("falls back without writing for malformed preferences %s", (raw) => {
    const { prefs, storage } = memoryStorage(raw);
    expect(prefs.current()).toEqual({ consent: "unanswered", hidden: [], theme: "device" });
    expect(storage.setItem).not.toHaveBeenCalled();
    expect(storage.removeItem).not.toHaveBeenCalled();
  });

  it("ignores retired section IDs and preserves the saved theme", () => {
    const { prefs, storage } = memoryStorage('{"v":1,"hidden":["invalid","tech"],"theme":"dark"}');
    expect(prefs.current()).toEqual({ consent: "allowed", hidden: ["tech"], theme: "dark" });
    expect(storage.setItem).not.toHaveBeenCalled();
    expect(storage.removeItem).not.toHaveBeenCalled();
  });

  it("keeps the current page usable when storage access throws", () => {
    const prefs = createPreferences(() => {
      throw new Error("Storage is blocked");
    });
    expect(prefs.current().theme).toBe("device");
    prefs.setRemember(true);
    prefs.setTheme("dark");
    expect(prefs.current().theme).toBe("dark");
    expect(() => {
      prefs.clear();
    }).not.toThrow();
    expect(prefs.current().theme).toBe("device");
  });
});
