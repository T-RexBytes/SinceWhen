import { describe, expect, it } from "vitest";
import {
  parseRoute,
  routeHash,
  routeTitle,
  startRouter,
  type Route,
  type RouterHost,
} from "../src/router";

describe("parseRoute (TRD §11.2)", () => {
  it("parses every known route", () => {
    expect(parseRoute("")).toEqual({ name: "front" });
    expect(parseRoute("#/")).toEqual({ name: "front" });
    expect(parseRoute("#/story/abc123def0")).toEqual({ name: "story", id: "abc123def0" });
    expect(parseRoute("#/editions")).toEqual({ name: "editions" });
    expect(parseRoute("#/edition/2026-12-04-daily")).toEqual({
      name: "edition",
      key: "2026-12-04-daily",
    });
    expect(parseRoute("#/about")).toEqual({ name: "about" });
    expect(parseRoute("#/legal")).toEqual({ name: "legal" });
  });
  it("sends unknown or malformed routes to the front page", () => {
    for (const h of [
      "#/nope",
      "#/story",
      "#/story/a/b",
      "#/story/<x>",
      "#/about/x",
      "#/edition/",
      "#/edition/2026-12-06-daily",
      "#/edition/2026-12-07-weekly",
      "#/edition/2026-12-04-morning",
      "#/edition/2026-02-30-daily",
      "#foo",
    ]) {
      expect(parseRoute(h)).toEqual({ name: "front" });
    }
  });
  it("round-trips through routeHash", () => {
    const routes: Route[] = [
      { name: "front" },
      { name: "story", id: "abc" },
      { name: "editions" },
      { name: "edition", key: "2026-12-06-weekly" },
      { name: "about" },
      { name: "legal" },
    ];
    for (const r of routes) expect(parseRoute(routeHash(r))).toEqual(r);
  });
  it("gives each route a title", () => {
    expect(routeTitle({ name: "front" })).toBe("Since When");
    for (const h of [
      "#/story/a",
      "#/editions",
      "#/edition/2026-12-04-daily",
      "#/about",
      "#/legal",
    ]) {
      expect(routeTitle(parseRoute(h))).toContain("Since When");
    }
  });
});

interface FakeHost extends RouterHost {
  fire: () => void;
  replaced: string[];
  assigned: string[];
}

function fakeHost(hash: string): FakeHost {
  let listener: () => void = () => undefined;
  const replaced: string[] = [];
  const assigned: string[] = [];
  const location = {
    _hash: hash,
    get hash(): string {
      return this._hash;
    },
    set hash(v: string) {
      assigned.push(v);
      this._hash = v;
    },
  };
  return {
    location,
    history: {
      replaceState: (_d, _u, url) => {
        replaced.push(url);
        location._hash = url;
      },
    },
    document: { title: "" },
    addEventListener: (_t, l) => {
      listener = l;
    },
    fire: () => {
      listener();
    },
    replaced,
    assigned,
  };
}

describe("startRouter", () => {
  it("keeps section and skip-link fragments on the front page", () => {
    const host = fakeHost("#tech");
    const current = startRouter(host, () => undefined);
    expect(current()).toEqual({ name: "front" });
    host.location.hash = "#news";
    host.fire();
    expect(current()).toEqual({ name: "front" });
    expect(host.replaced).toEqual([]);
  });
  it("routes now and on hash change, setting the title", () => {
    const host = fakeHost("#/about");
    const seen: string[] = [];
    const current = startRouter(host, (r) => seen.push(r.name));
    expect(seen).toEqual(["about"]);
    expect(host.document.title).toContain("How this paper is made");
    host.location.hash = "#/legal";
    host.fire();
    expect(seen).toEqual(["about", "legal"]);
    expect(current()).toEqual({ name: "legal" });
  });
  it("normalises an unknown route with replaceState and renders at once (no back-button trap)", () => {
    const host = fakeHost("#/nope");
    const seen: string[] = [];
    startRouter(host, (r) => seen.push(r.name));
    expect(host.replaced).toEqual(["#/"]);
    expect(host.assigned).toEqual([]); // never assigns location.hash
    expect(host.location.hash).toBe("#/");
    expect(seen).toEqual(["front"]);
  });
  it("renders an empty hash as the front page without rewriting", () => {
    const host = fakeHost("");
    const seen: string[] = [];
    startRouter(host, (r) => seen.push(r.name));
    expect(host.replaced).toEqual([]);
    expect(seen).toEqual(["front"]);
  });
});
