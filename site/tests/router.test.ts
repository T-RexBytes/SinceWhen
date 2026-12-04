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
    expect(parseRoute("#/edition/2026-12-04-morning")).toEqual({
      name: "edition",
      key: "2026-12-04-morning",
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
      { name: "edition", key: "k-1" },
      { name: "about" },
      { name: "legal" },
    ];
    for (const r of routes) expect(parseRoute(routeHash(r))).toEqual(r);
  });
  it("gives each route a title", () => {
    expect(routeTitle({ name: "front" })).toBe("Since When");
    for (const h of ["#/story/a", "#/editions", "#/edition/k", "#/about", "#/legal"]) {
      expect(routeTitle(parseRoute(h))).toContain("Since When");
    }
  });
});

function fakeHost(hash: string): RouterHost & { fire: () => void } {
  let listener: () => void = () => undefined;
  return {
    location: { hash },
    document: { title: "" },
    addEventListener: (_t, l) => {
      listener = l;
    },
    fire: () => {
      listener();
    },
  };
}

describe("startRouter", () => {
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
  it("rewrites an unknown route to #/ and then renders the front page", () => {
    const host = fakeHost("#/nope");
    const seen: string[] = [];
    startRouter(host, (r) => seen.push(r.name));
    expect(host.location.hash).toBe("#/");
    expect(seen).toEqual([]); // waits for the hashchange the rewrite triggers
    host.fire();
    expect(seen).toEqual(["front"]);
  });
  it("renders an empty hash as the front page without rewriting", () => {
    const host = fakeHost("");
    const seen: string[] = [];
    startRouter(host, (r) => seen.push(r.name));
    expect(host.location.hash).toBe("");
    expect(seen).toEqual(["front"]);
  });
});
