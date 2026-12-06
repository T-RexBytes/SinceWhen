import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import sample from "../../fixtures/schemas/edition.json";
import { renderCard } from "../src/render/card";
import { renderFooter, renderMasthead } from "../src/render/masthead";
import { followScroll, renderNav, setNavLocation } from "../src/render/nav";
import { renderEditionSections } from "../src/render/section";
import type { Edition, Story } from "../src/types";

// Vitest runs in Node. Record the DOM operations the renderers use without a browser or DOM package.
class TestElement {
  readonly children: (TestElement | string)[] = [];
  readonly attributes = new Map<string, string>();
  className = "";
  id = "";
  href = "";
  dateTime = "";
  title = "";
  top = 0;
  private text = "";

  constructor(readonly tag: string) {}

  get textContent(): string {
    return (
      this.text +
      this.children.map((child) => (typeof child === "string" ? child : child.textContent)).join("")
    );
  }

  set textContent(text: string) {
    this.text = text;
    this.children.length = 0;
  }

  append(...children: (TestElement | string)[]): void {
    this.children.push(...children);
  }

  addEventListener(): void {
    // Browser interactions are covered by Playwright.
  }

  setAttribute(name: string, value: string): void {
    this.attributes.set(name, value);
  }

  removeAttribute(name: string): void {
    this.attributes.delete(name);
  }

  get hash(): string {
    return this.href;
  }

  getBoundingClientRect(): { top: number } {
    return { top: this.top };
  }

  querySelectorAll(tag: string): TestElement[] {
    return this.descendants(tag);
  }

  querySelector(tag: string): TestElement | null {
    return this.descendants(tag)[0] ?? null;
  }

  descendants(tag: string): TestElement[] {
    return this.children.flatMap((child) => {
      if (typeof child === "string") return [];
      return [...(child.tag === tag ? [child] : []), ...child.descendants(tag)];
    });
  }
}

function inspect(element: HTMLElement): TestElement {
  if (!(element instanceof TestElement)) throw new Error("Expected a test DOM element");
  return element;
}

// The Python schema round-trip tests validate the JSON, including the three-item bullet tuples.
const edition = sample as unknown as Edition;
const now = Date.parse(edition.release_at);
const [trending] = edition.trending;
const [tech] = edition.sections.tech;
const [forming] = edition.forming;
if (trending === undefined || tech === undefined || forming === undefined) {
  throw new Error("The edition fixture needs a story in Trending, Tech and Forming");
}

beforeEach(() => {
  vi.stubGlobal("document", {
    createElement: (tag: string) => new TestElement(tag),
    documentElement: { scrollHeight: 1000 },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("masthead and footer", () => {
  it("prints the edition, next release and archive link in IST", () => {
    const header = inspect(renderMasthead(edition, now));
    expect(header.tag).toBe("header");
    expect(header.descendants("h1").map((el) => el.textContent)).toEqual(["Since When"]);
    expect(header.textContent).toContain("MORNING EDITION · Friday, 4 December 2026 · 8:00 AM IST");
    expect(header.textContent).toContain("Next edition tomorrow at 8:00 AM IST");
    expect(header.descendants("time").map((el) => el.dateTime)).toEqual([
      edition.release_at,
      "2026-12-05T02:30:00.000Z",
    ]);
    expect(header.descendants("button").map((el) => el.textContent)).toEqual(["Settings", "Dark"]);
    expect(inspect(renderMasthead({ ...edition, kind: "evening" }, null)).textContent).toContain(
      "EVENING EDITION",
    );
    const past = inspect(renderMasthead(edition, now, true, true));
    expect(past.textContent).toContain("PAST EDITION");
    expect(past.textContent).not.toContain("Next edition");
    expect(past.descendants("a").map((el) => [el.textContent, el.href])).toEqual([
      ["Go to today's edition", "#/"],
    ]);
    expect(inspect(renderMasthead(null, null)).descendants("time")).toEqual([]);
  });

  it("uses today when the next release is on the current IST day", () => {
    const beforeSundayRelease = Date.parse("2026-12-05T19:00:00Z");
    expect(inspect(renderMasthead(edition, beforeSundayRelease)).textContent).toContain(
      "Next edition today at 8:00 AM IST",
    );
  });

  it("prints footer counts, unreachable-source variants and policy links", () => {
    const footer = inspect(renderFooter(edition.stats));
    expect(footer.tag).toBe("footer");
    expect(footer.textContent).toContain(
      "This edition: 2,140 items read · 312 stories found · 2 printed · 1 forming · 3 sources unreachable",
    );
    expect(footer.textContent).toContain("No accounts, ads or tracking.");
    expect(footer.descendants("a").map((el) => [el.textContent, el.href])).toEqual([
      ["How this paper is made", "#/about"],
      ["Past editions", "#/editions"],
      ["Disclaimer & Privacy", "#/legal"],
    ]);
    expect(
      inspect(renderFooter({ ...edition.stats, sources_unreachable: 1 })).textContent,
    ).toContain("1 source unreachable");
    expect(
      inspect(renderFooter({ ...edition.stats, sources_unreachable: 0 })).textContent,
    ).not.toContain("unreachable");
    expect(inspect(renderFooter()).textContent).not.toContain("This edition");
  });

  it("credits original reporting to its publishers in the footer", () => {
    expect(
      inspect(renderFooter())
        .descendants("p")
        .map((el) => el.textContent),
    ).toContain("Original reporting belongs to its publishers. Every story links to its sources.");
  });
});

describe("section nav", () => {
  it("links every section in edition order and marks the active location", () => {
    const nav = inspect(renderNav("#tech"));
    expect(nav.tag).toBe("nav");
    expect(nav.descendants("a").map((el) => [el.textContent, el.href])).toEqual([
      ["Trending", "#trending"],
      ["World", "#world"],
      ["Tools & Agents", "#tools_agents"],
      ["Research", "#research"],
      ["Tech", "#tech"],
      ["Industry & Policy", "#industry_policy"],
      ["Forming", "#forming"],
    ]);
    expect(
      nav
        .descendants("a")
        .filter((el) => el.attributes.has("aria-current"))
        .map((el) => el.href),
    ).toEqual(["#tech"]);
  });

  it("moves the active underline on jumps and as section headings pass the sticky nav", () => {
    const nav = renderNav();
    const links = inspect(nav).descendants("a");
    const active = (): string | undefined =>
      links.find((link) => link.attributes.has("aria-current"))?.href;
    setNavLocation(nav, "#forming");
    expect(active()).toBe("#forming");

    const sections = renderEditionSections(edition, now);
    sections.map(inspect).forEach((section, index) => {
      section.top = index * 50;
    });
    vi.stubGlobal("getComputedStyle", () => ({ scrollMarginTop: "68px" }));
    const viewport = { scrollY: 50, innerHeight: 800 };
    vi.stubGlobal("window", viewport);
    followScroll(nav, sections);
    expect(active()).toBe("#world");
    followScroll(nav, []);
    expect(active()).toBe("#world");
    viewport.scrollY = 200;
    followScroll(nav, sections);
    expect(active()).toBe("#forming");
  });
});

describe("story cards", () => {
  it("renders one headline-named link with all bullets, verified labels and timestamp", () => {
    const story: Story = { ...trending, headline: "<b>Literal headline</b>" };
    const card = inspect(renderCard(story, now, "trending-lead"));
    expect(card.tag).toBe("article");
    const [link] = card.descendants("a");
    const [headline] = card.descendants("h3");
    expect(card.descendants("a")).toHaveLength(1);
    expect(link?.href).toBe(`#/story/${story.id}`);
    expect(link?.attributes.get("aria-labelledby")).toBe(headline?.id);
    expect(headline?.textContent).toBe(story.headline);
    expect(headline?.className).toContain("t-lead");
    expect(link?.descendants("li").map((el) => el.textContent)).toEqual(story.bullets);
    expect(card.textContent).toContain("UPDATE · FIGURES DIFFER · TECH NEWS");
    expect(card.textContent).toContain("3 sources · 50m ago");
    expect(card.descendants("time")[0]).toMatchObject({
      dateTime: story.updated,
      title: "4 December 2026, 7:10 AM IST",
    });
    expect(link?.descendants("details")).toEqual([]);
    expect(card.descendants("details")[0]?.textContent).toContain("4 December 2026, 7:10 AM IST");
    expect(card.textContent).not.toContain("CONFIRMED");
    expect(card.textContent).not.toContain("CLAIM");
  });

  it("uses source plurals and IST calendar-day relative times", () => {
    const results = [
      ["2026-12-04T02:29:45Z", "Just now"],
      ["2026-12-04T00:20:00Z", "2h ago"],
      ["2026-12-03T13:30:00Z", "Yesterday, 7:00 PM"],
      ["2026-12-01T02:30:00Z", "Tue, 8:00 AM"],
    ] as const;
    for (const [updated, expected] of results) {
      const card = inspect(renderCard({ ...tech, updated, independent_count: 1 }, now));
      expect(card.descendants("time")[0]?.textContent).toBe(expected);
      expect(card.textContent).toContain("1 source ·");
      expect(card.textContent).toContain("NEW");
    }
    expect(inspect(renderCard(forming, now)).textContent).toMatch(/^FORMING/);
  });
});

describe("edition sections", () => {
  it("keeps ranked leads and supporting cards in reading order without repeating Trending", () => {
    const supporting = Array.from({ length: 4 }, (_, index) => ({
      ...trending,
      id: `trending-${String(index)}`,
      headline: `Trending ${String(index)}`,
    }));
    const ranked = Array.from({ length: 3 }, (_, index) => ({
      ...tech,
      id: `tech-${String(index)}`,
      headline: `Tech ${String(index)}`,
    }));
    const sections = renderEditionSections(
      {
        ...edition,
        trending: [trending, ...supporting],
        sections: { ...edition.sections, tech: [trending, tech, ...ranked] },
      },
      now,
    ).map(inspect);
    expect(sections.map((el) => el.id)).toEqual([
      "trending",
      "world",
      "tools_agents",
      "research",
      "tech",
      "industry_policy",
      "forming",
    ]);
    const [trends, world, , , technology, , formingSection] = sections;
    expect(trends?.descendants("h3").map((el) => el.textContent)).toEqual([
      trending.headline,
      ...supporting.map((story) => story.headline),
    ]);
    expect(trends?.descendants("h3")[0]?.className).toBe("t-lead");
    expect(technology?.descendants("h3").map((el) => el.textContent)).toEqual([
      tech.headline,
      ...ranked.map((story) => story.headline),
    ]);
    expect(technology?.descendants("h3")[0]?.className).toBe("t-section-lead");
    expect(technology?.descendants("div").some((el) => el.className === "columns")).toBe(true);
    expect(world?.textContent).toContain("No confirmed stories in this section this edition.");
    expect(formingSection?.textContent).toContain("Reported, not yet verified");
    expect(formingSection?.descendants("h3")[0]?.className).toBe("t-headline");
    expect(formingSection?.descendants("article")).toHaveLength(1);
  });

  it("renders empty editions without adding placeholder cards", () => {
    const sections = renderEditionSections({ ...edition, trending: [], forming: [] }, now).map(
      inspect,
    );
    expect(sections[0]?.textContent).toContain(
      "No confirmed stories in this section this edition.",
    );
    expect(sections.at(-1)?.textContent).toBe("FORMINGReported, not yet verified");
    expect(sections.at(-1)?.descendants("article")).toEqual([]);
  });
});
