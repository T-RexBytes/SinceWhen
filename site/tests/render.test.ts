import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import sample from "../../fixtures/schemas/edition.json";
import { renderAbout } from "../src/render/about";
import { renderCard } from "../src/render/card";
import { renderEditions } from "../src/render/editions";
import { renderLegal } from "../src/render/legal";
import { renderFooter, renderMasthead, renderReaderTools } from "../src/render/masthead";
import { followScroll, renderNav, setNavLocation } from "../src/render/nav";
import { renderEditionSections } from "../src/render/section";
import { renderSettings } from "../src/render/settings";
import { renderDelayed, renderError, renderLoading, renderStoryGone } from "../src/render/states";
import { findEditionStory, renderStory } from "../src/render/story";
import type { ArchiveEntry, Edition, Story } from "../src/types";

// Vitest runs in Node. Record the DOM operations the renderers use without a browser or DOM package.
class TestElement {
  readonly children: (TestElement | string)[] = [];
  readonly attributes = new Map<string, string>();
  className = "";
  id = "";
  href = "";
  target = "";
  rel = "";
  rowSpan = 1;
  checked = false;
  type = "";
  dateTime = "";
  title = "";
  top = 0;
  bottom = 0;
  hidden = false;
  isConnected = true;
  click?: () => void;
  change?: () => void;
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

  replaceChildren(...children: TestElement[]): void {
    this.textContent = "";
    this.append(...children);
  }

  addEventListener(type: string, listener: () => void): void {
    if (type === "click") this.click = listener;
    if (type === "change") this.change = listener;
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

  getBoundingClientRect(): { top: number; bottom: number } {
    return { top: this.top, bottom: this.bottom };
  }

  focus(): void {
    // Boot uses focus to keep keyboard users at the new state.
  }

  querySelectorAll(tag: string): TestElement[] {
    return this.descendants(tag);
  }

  querySelector(tag: string): TestElement | null {
    if (tag === "#news") return this.descendants("main")[0] ?? null;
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

// The Python schema round-trip tests validate the JSON.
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

describe("story page", () => {
  const page = (story = trending, next?: Story): TestElement => inspect(renderStory(story, next));

  const headings = (story: TestElement): string[] =>
    story.descendants("h2").map((node) => node.textContent);

  it("finds Trending, section and Forming stories and skips repeated IDs in Next", () => {
    const withDuplicate: Edition = {
      ...edition,
      sections: { ...edition.sections, tech: [trending, tech] },
    };
    expect(findEditionStory(withDuplicate, trending.id)).toEqual({ story: trending, next: tech });
    expect(findEditionStory(withDuplicate, tech.id)).toEqual({ story: tech, next: undefined });
    expect(findEditionStory(withDuplicate, forming.id)).toEqual({
      story: forming,
      next: undefined,
    });
    expect(findEditionStory(withDuplicate, "unknown")).toBeUndefined();
  });

  it("renders the story header, IST metadata and brief in reading order", () => {
    const story = page({ ...trending, headline: "<b>Literal headline</b>" });
    expect(story.descendants("h1").map((node) => node.textContent)).toEqual([
      "<b>Literal headline</b>",
    ]);
    expect(story.textContent).toContain("Tech News · UPDATE");
    expect(story.textContent).toContain("First seen 3 Dec, 6:40 PM");
    expect(story.textContent).toContain("Updated 4 Dec, 7:10 AM");
    expect(story.textContent).toContain("3 independent sources");
    expect(
      story
        .descendants("time")
        .slice(0, 2)
        .map((node) => node.dateTime),
    ).toEqual([trending.first_seen, trending.updated]);
    expect(story.textContent).toContain(trending.brief?.what);
    expect(story.textContent).toContain(trending.brief?.why);
    expect(headings(story)).toEqual([
      "KEY NUMBERS",
      "CONFIRMED",
      "CLAIMED",
      "TIMELINE",
      "Read the full reports",
    ]);
    expect(story.descendants("button").map((node) => node.textContent)).toEqual(["Copy link"]);
  });

  it("groups disputed values once and resolves their outlets and units", () => {
    const table = page().descendants("table")[0];
    expect(
      table
        ?.descendants("thead")[0]
        ?.descendants("th")
        .map((node) => node.textContent),
    ).toEqual(["What", "Value", "Label", "Source"]);
    const [dispute, confirmed] = table?.descendants("tbody") ?? [];
    expect(dispute?.descendants("tr")).toHaveLength(2);
    expect(dispute?.descendants("th")[0]).toMatchObject({ rowSpan: 2 });
    expect(dispute?.textContent.match(/FIGURES DIFFER/g)).toHaveLength(1);
    expect(dispute?.textContent).toContain("parameters");
    expect(dispute?.descendants("tr")[0]?.textContent).toContain("Reuters");
    expect(dispute?.descendants("tr")[1]?.textContent).toContain("The Verge");
    expect(confirmed?.textContent).toContain("20");
    expect(confirmed?.textContent).toContain("%");
    expect(confirmed?.textContent).toContain("Reuters, Ars Technica");
  });

  it("labels facts and attributes claims and evidence outlets", () => {
    const facts = page().descendants("ul").slice(0, 2);
    expect(facts[0]?.textContent).toContain("CONFIRMED");
    expect(facts[0]?.textContent).toContain("Reuters, The Verge");
    expect(facts[1]?.textContent).toContain("CLAIM");
    expect(facts[1]?.textContent).toContain("(claimed by Acme)");
    expect(facts[1]?.textContent).toContain("Ars Technica");
  });

  it("shows update timeline entries newest first with machine-readable IST dates", () => {
    const story = page({ ...trending, timeline: [...trending.timeline].reverse() });
    expect(
      story
        .descendants("ol")[0]
        ?.descendants("time")
        .map((node) => node.dateTime),
    ).toEqual(trending.timeline.map(({ at }) => at));
    expect(story.descendants("ol")[0]?.textContent).toContain("4 Dec, 7:10 AM");
    expect(story.descendants("ol")[0]?.textContent).toContain(trending.timeline[0]?.text);
  });

  it("prints HTTPS sources with dates and reasons and leaves unsafe URLs as text", () => {
    const stories = trending.sources.map((source, index) =>
      index === 0 ? source : { ...source, url: index === 1 ? "http://example.com/" : "#local" },
    );
    const story = page({ ...trending, sources: stories });
    expect(story.descendants("a")[0]).toMatchObject({
      href: stories[0]?.url,
      target: "_blank",
      rel: "noopener noreferrer",
    });
    expect(story.descendants("a")).toHaveLength(2); // One source and the back link.
    for (const source of stories) {
      expect(story.textContent).toContain(source.outlet);
      expect(story.textContent).toContain(source.title);
      if (source.why === `Report from ${source.outlet}`) {
        expect(story.textContent).not.toContain(source.why);
      } else expect(story.textContent).toContain(source.why);
      expect(story.descendants("time").map((node) => node.dateTime)).toContain(source.published_at);
    }
  });

  it("prints AI or plain disclosure with next and back navigation", () => {
    expect(page().textContent).toContain(
      "Written by AI from the sources above and checked against them.",
    );
    const plain = page({ ...trending, written_by: "plain" }, tech);
    expect(plain.textContent).toContain("Text taken directly from the sources.");
    expect(
      plain
        .descendants("a")
        .slice(-2)
        .map((node) => [node.textContent, node.href]),
    ).toEqual([
      ["Back to the front page", "#/"],
      [`Next in Tech News: ${tech.headline}`, `#/story/${tech.id}`],
    ]);
    expect(page().textContent).not.toContain("Next in");
  });

  it("reads the bullets and retains facts when the story has no brief", () => {
    const story = page({ ...trending, brief: null });
    expect(trending.bullets.every((sentence) => story.textContent.includes(sentence))).toBe(true);
    expect(headings(story)).toEqual([
      "KEY NUMBERS",
      "CONFIRMED",
      "CLAIMED",
      "TIMELINE",
      "Read the full reports",
    ]);
  });

  it("reads a brief that has no why", () => {
    const story = page({ ...tech, bullets: [] });
    expect(story.descendants("p").find((node) => node.className === "opening")?.textContent).toBe(
      tech.brief?.what,
    );
  });

  it("omits numbers and fact headings when there are no printable rows", () => {
    expect(headings(page({ ...trending, facts: [] }))).toEqual([
      "TIMELINE",
      "Read the full reports",
    ]);
  });

  it("omits empty numbers and fact sections independently", () => {
    const brief = trending.brief;
    if (brief === null) throw new Error("Expected a full brief fixture");
    expect(
      headings(page({ ...trending, brief: { ...brief, confirmed: [], numbers: [] } })),
    ).toEqual(["CLAIMED", "TIMELINE", "Read the full reports"]);
    expect(headings(page(tech))).not.toContain("CLAIMED");
  });

  it("omits the timeline for an update with no entries or a new story", () => {
    expect(headings(page({ ...trending, timeline: [] }))).not.toContain("TIMELINE");
    expect(headings(page({ ...trending, status: "new" }))).not.toContain("TIMELINE");
  });

  it("omits sources when no source references are present", () => {
    expect(headings(page({ ...trending, sources: [] }))).not.toContain("Read the full reports");
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("reader pages and states", () => {
  it("lists retained released editions newest first with IST dates and archive links", () => {
    const entry = (key: string, release_at: string): ArchiveEntry => ({
      key,
      kind: "daily",
      release_at,
      path: `editions/${key}.json`,
      printed: 34,
    });
    const page = inspect(
      renderEditions(
        {
          schema_version: 1,
          editions: [
            entry("2026-11-27-daily", "2026-11-27T08:00:00+05:30"),
            entry("2026-12-06-weekly", "2026-12-06T08:00:00+05:30"),
            entry("2026-11-26-daily", "2026-11-26T08:00:00+05:30"),
            entry("2026-12-04-daily", edition.release_at),
          ],
        },
        now,
      ),
    );
    expect(page.descendants("h1").map((el) => el.textContent)).toEqual(["Past editions"]);
    expect(page.descendants("a").map((el) => [el.href, el.textContent])).toEqual([
      ["#/edition/2026-12-04-daily", "4 Dec, 8:00 AM IST · Daily · 34 stories"],
      ["#/edition/2026-11-27-daily", "27 Nov, 8:00 AM IST · Daily · 34 stories"],
    ]);
    expect(page.textContent).toContain("Editions are kept for 7 days.");
    expect(inspect(renderEditions(undefined, now)).descendants("a")).toEqual([]);
  });

  it("renders About copy, links and the latest run numbers when available", () => {
    const page = inspect(renderAbout(edition.stats));
    expect(page.descendants("h1").map((el) => el.textContent)).toEqual(["How this paper is made"]);
    expect(page.descendants("h2").map((el) => el.textContent)).toEqual([
      "WHEN IT'S PUBLISHED",
      "WHAT IT COVERS",
      "THE BAR",
      "WHAT IS LEFT OUT",
      "HOW SOURCES ARE CHOSEN",
      "HOW AI IS USED",
      "HEADLINES",
      "THIS EDITION",
      "PRIVACY",
      "OPEN SOURCE",
    ]);
    expect(page.textContent).toContain(
      "2,140 items read · 312 stories found · 2 printed · 1 forming · 47 sources reached, 3 unreachable.",
    );
    expect(page.descendants("a").map((el) => [el.textContent, el.href])).toEqual([
      ["Disclaimer & Privacy", "#/legal"],
      ["github.com/t-rexbytes/SinceWhen", "https://github.com/t-rexbytes/SinceWhen"],
    ]);
    expect(inspect(renderAbout()).textContent).not.toContain("THIS EDITION");
  });

  it("renders all three Legal policies, the policy date and both removal contacts", () => {
    const page = inspect(renderLegal());
    expect(page.descendants("h1").map((el) => el.textContent)).toEqual(["Disclaimer & Privacy"]);
    expect(page.descendants("h2").map((el) => el.textContent)).toEqual([
      "Disclaimer",
      "Privacy Policy",
      "AI policy",
    ]);
    expect(page.descendants("time")[0]?.textContent).toMatch(/^\d{1,2} [A-Z][a-z]+ \d{4}$/);
    expect(page.textContent.match(/github\.com\/T-RexBytes\/SinceWhen\/issues/g)).toHaveLength(2);
    expect(page.textContent).toContain(
      "Open Settings and choose Clear my data, or clear this site's data in your browser settings.",
    );
    const [stored, ...policies] = page.descendants("ul");
    expect(stored?.descendants("li").map((el) => el.textContent)).toEqual([
      "the sections you've hidden",
      "your theme (device, light or dark)",
    ]);
    expect(policies.map((el) => el.descendants("li").length)).toEqual([3, 3]);
  });

  it("announces loading after one second", () => {
    vi.useFakeTimers();
    try {
      const state = inspect(renderLoading());
      expect(state.attributes.get("role")).toBe("status");
      vi.advanceTimersByTime(999);
      expect(state.textContent).toBe("");
      vi.advanceTimersByTime(1);
      expect(state.textContent).toBe("Loading the edition…");
    } finally {
      vi.useRealTimers();
    }
  });

  it("names the delayed and fallback editions using the fallback release date in IST", () => {
    expect(inspect(renderDelayed("2026-12-06-weekly", edition)).textContent).toBe(
      "The weekly edition is delayed. You're reading the daily edition of 4 December.",
    );
    expect(
      inspect(
        renderDelayed("2026-12-07-daily", {
          ...edition,
          key: "2026-12-06-weekly",
          release_at: "2026-12-06T08:00:00+05:30",
        }),
      ).textContent,
    ).toBe("The daily edition is delayed. You're reading the weekly edition of 6 December.");
  });

  it("shows the documented empty-section text", () => {
    const world = renderEditionSections(edition)
      .map(inspect)
      .find((el) => el.id === "world");
    expect(world?.textContent).toContain("No confirmed stories in this section this edition.");
  });

  it("links from a missing story back to the front page", () => {
    const state = inspect(renderStoryGone());
    expect(state.descendants("p")[0]?.textContent).toBe(
      "This story is no longer in the archive. Stories are kept for 7 days.",
    );
    expect(state.descendants("a")[0]).toMatchObject({
      textContent: "Go to the front page",
      href: "#/",
    });
  });

  it("shows the edition error and invokes retry from the text button", () => {
    const retry = vi.fn();
    const state = inspect(renderError(retry));
    expect(state.descendants("p")[0]?.textContent).toBe("The edition couldn't be loaded.");
    const button = state.descendants("button")[0];
    expect(button?.textContent).toBe("Try again");
    button?.click?.();
    expect(retry).toHaveBeenCalledOnce();
  });

  it("boots through a missing index, an empty index and a successful retry", async () => {
    vi.useFakeTimers();
    try {
      const app = new TestElement("div");
      const main = (): TestElement | undefined => app.querySelector("main") ?? undefined;
      const retry = (): void => {
        const button = main()?.querySelector("button");
        expect(button?.textContent).toBe("Try again");
        button?.click?.();
      };
      const location = { hash: "" };
      let hashchange = (): void => undefined;
      const browserDocument = {
        createElement: (tag: string) => new TestElement(tag),
        getElementById: () => app,
        documentElement: new TestElement("html"),
        title: "",
      };
      vi.stubGlobal("document", browserDocument);
      vi.stubGlobal("window", {
        location,
        document: browserDocument,
        matchMedia: () => ({ matches: false, addEventListener: () => undefined }),
        addEventListener: (event: string, listener: () => void) => {
          if (event === "hashchange") hashchange = listener;
        },
        scrollTo: () => undefined,
      });

      let finishIndex: (response: Response) => void = () => undefined;
      const firstIndex = new Promise<Response>((resolve) => {
        finishIndex = resolve;
      });
      let attempts = 0;
      vi.stubGlobal("fetch", (url: string, init?: RequestInit) => {
        if (init?.method === "HEAD") {
          return Promise.resolve(
            new Response(null, { headers: { Date: new Date(now).toUTCString() } }),
          );
        }
        if (url === "data/index.json") {
          attempts += 1;
          if (attempts === 1) return firstIndex;
          const entries =
            attempts === 2
              ? []
              : [
                  {
                    key: edition.key,
                    kind: edition.kind,
                    release_at: edition.release_at,
                    path: `editions/${edition.key}.json`,
                    printed: edition.stats.printed,
                  },
                ];
          return Promise.resolve(Response.json({ schema_version: 1, editions: entries }));
        }
        if (url === "data/status.json") return Promise.resolve(Response.json({ state: "live" }));
        return Promise.resolve(Response.json(edition));
      });

      await import("../src/main");
      expect(app.querySelector("nav")).toBeNull();
      expect(app.querySelector("button")?.textContent).toBe("Settings");
      expect(main()?.textContent).toBe("");
      await vi.advanceTimersByTimeAsync(1000);
      expect(main()?.textContent).toBe("Loading the edition…");
      finishIndex(new Response(null, { status: 404 }));
      await vi.advanceTimersByTimeAsync(0);
      expect(main()?.textContent).toContain("The edition couldn't be loaded.");
      retry();
      await vi.advanceTimersByTimeAsync(0);
      expect(main()?.textContent).toContain("The edition couldn't be loaded.");
      retry();
      await vi.advanceTimersByTimeAsync(0);
      expect(main()?.textContent).toContain(trending.headline);
      location.hash = "#/about";
      hashchange();
      expect(main()?.textContent).toContain("47 sources reached, 3 unreachable.");
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("masthead and footer", () => {
  it("prints the edition, next release and archive link in IST", () => {
    const header = inspect(renderMasthead(edition));
    expect(header.tag).toBe("header");
    expect(header.descendants("h1").map((el) => el.textContent)).toEqual(["Since When"]);
    expect(header.textContent).toContain(
      "Checked news, once a dayFriday, 4 December 2026Daily EditionFree",
    );
    expect(header.descendants("time").map((el) => el.dateTime)).toEqual([edition.release_at]);
    const footer = inspect(renderFooter(undefined, now));
    expect(footer.textContent).toContain("Next edition tomorrow, 5 Dec, 8:00 AM IST");
    expect(footer.descendants("time")[0]?.dateTime).toBe("2026-12-05T02:30:00.000Z");
    const tools = inspect(renderReaderTools(false, { settings: vi.fn(), toggleTheme: vi.fn() }));
    expect(tools.descendants("button").map((el) => el.textContent)).toEqual(["Settings", "Dark"]);
    expect(tools.descendants("a")[0]?.href).toBe("#/about");
    const sunday: Edition = {
      ...edition,
      key: "2026-12-06-weekly",
      kind: "weekly",
      date: "2026-12-06",
      release_at: "2026-12-06T08:00:00+05:30",
    };
    expect(inspect(renderMasthead(sunday)).textContent).toContain(
      "Sunday, 6 December 2026Weekly EditionFree",
    );
    const past = inspect(renderMasthead(edition, true));
    expect(past.textContent).toContain("Past Edition");
    expect(past.textContent).not.toContain("Next edition");
    expect(past.descendants("a").map((el) => [el.textContent, el.href])).toEqual([
      ["Go to today's edition", "#/"],
    ]);
    expect(inspect(renderMasthead(null)).descendants("time")).toEqual([]);
  });

  it("uses today when the next release is on the current IST day", () => {
    const beforeSundayRelease = Date.parse("2026-12-05T19:00:00Z");
    expect(inspect(renderFooter(undefined, beforeSundayRelease)).textContent).toContain(
      "Next edition today, 6 Dec, 8:00 AM IST",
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
  const tools = (): HTMLElement =>
    renderReaderTools(false, { settings: vi.fn(), toggleTheme: vi.fn() });

  it("links populated sections in edition order and marks the active location", () => {
    const nav = inspect(renderNav(["trending", "tech", "forming"], tools(), "#tech"));
    expect(nav.tag).toBe("nav");
    expect(nav.descendants("a").map((el) => [el.textContent, el.href])).toEqual([
      ["Top stories", "#trending"],
      ["Tech", "#tech"],
      ["Still forming", "#forming"],
      ["About", "#/about"],
    ]);
    expect(
      nav
        .descendants("a")
        .filter((el) => el.attributes.has("aria-current"))
        .map((el) => el.href),
    ).toEqual(["#tech"]);
  });

  it("moves the active underline on jumps and as section headings pass the sticky nav", () => {
    const nav = renderNav(["trending", "tech", "forming"], tools());
    const links = inspect(nav).descendants("a");
    const active = (): string | undefined =>
      links.find((link) => link.attributes.has("aria-current"))?.href;
    setNavLocation(nav, "#forming");
    expect(active()).toBe("#forming");

    const sections = renderEditionSections(edition).filter(({ id }) => id !== "world");
    inspect(nav).bottom = 48;
    inspect(sections[0] ?? nav).top = -100;
    inspect(sections[1] ?? nav).top = 60;
    inspect(sections[2] ?? nav).top = 140;
    const viewport = { scrollY: 50, innerHeight: 800 };
    vi.stubGlobal("window", viewport);
    followScroll(nav, sections);
    expect(active()).toBe("#tech");
    followScroll(nav, []);
    expect(active()).toBe("#tech");
    viewport.scrollY = 200;
    inspect(sections[2] ?? nav).top = 62;
    followScroll(nav, sections);
    expect(active()).toBe("#forming");
  });
});

describe("story cards", () => {
  it.each([0, 1, 2, 3])(
    "renders a plain card with %i sentences in separate paragraphs",
    (count) => {
      const story: Story = { ...tech, bullets: tech.bullets.slice(0, count), brief: null };
      const card = inspect(renderCard(story));
      expect(card.descendants("h3")[0]?.textContent).toBe(story.headline);
      expect(card.descendants("ul")).toHaveLength(0);
      const body = card.descendants("div").find((node) => node.className === "card-text");
      expect(body?.descendants("p").map((el) => el.textContent) ?? []).toEqual(story.bullets);
      expect(card.descendants("a")[0]?.href).toBe(`#/story/${story.id}`);
    },
  );

  it("renders one link named by its headline, with separate text, labels and timestamp", () => {
    const story: Story = { ...trending, headline: "<b>Literal headline</b>" };
    const card = inspect(renderCard(story, "front-lead"));
    expect(card.tag).toBe("article");
    const [headline] = card.descendants("h3");
    const [link] = headline?.descendants("a") ?? [];
    expect(headline?.descendants("a")).toHaveLength(1);
    expect(link?.href).toBe(`#/story/${story.id}`);
    expect(link?.textContent).toBe(story.headline);
    expect(link?.attributes.has("aria-labelledby")).toBe(false);
    expect(headline?.textContent).toBe(story.headline);
    expect(headline?.className).toContain("t-lead");
    expect(
      card
        .descendants("div")
        .find((node) => node.className === "card-text")
        ?.descendants("p")
        .map((el) => el.textContent),
    ).toEqual(story.bullets);
    expect(card.textContent).toContain("Tech News · UPDATE · FIGURES DIFFER");
    expect(card.textContent).toContain("From Reuters, The Verge and 1 more · 4 Dec, 7:10 AM IST");
    expect(card.descendants("time")[0]).toMatchObject({
      dateTime: story.updated,
      textContent: "4 Dec, 7:10 AM IST",
    });
    expect(link?.descendants("details")).toEqual([]);
    expect(card.descendants("details")).toEqual([]);
    expect(card.textContent).not.toContain("CONFIRMED");
    expect(card.textContent).not.toContain("CLAIM");
  });

  it("uses a single outlet name and fixed IST timestamps across calendar days", () => {
    const results = [
      ["2026-12-04T02:29:45Z", "4 Dec, 7:59 AM IST"],
      ["2026-12-04T00:20:00Z", "4 Dec, 5:50 AM IST"],
      ["2026-12-03T13:30:00Z", "3 Dec, 7:00 PM IST"],
      ["2026-12-01T02:30:00Z", "1 Dec, 8:00 AM IST"],
    ] as const;
    for (const [updated, expected] of results) {
      const card = inspect(renderCard({ ...tech, updated, sources: tech.sources.slice(0, 1) }));
      expect(card.descendants("time")[0]?.textContent).toBe(expected);
      expect(card.textContent).toContain(`From ${tech.sources[0]?.outlet ?? ""} ·`);
      expect(card.textContent).not.toContain("NEW");
    }
    expect(inspect(renderCard(forming)).textContent).toMatch(/^FORMING/);
  });
});

describe("edition sections", () => {
  it("keeps a named, compact unreachable notice and removes ordinary empty sections", () => {
    const printed = renderEditionSections(edition).map(inspect);
    const world = printed.find((el) => el.id === "world");
    expect(world?.className).toContain("empty-section");
    expect(world?.children.map((node) => (node instanceof TestElement ? node.tag : node))).toEqual([
      "h2",
      "p",
    ]);
    expect(world?.attributes.get("aria-labelledby")).toBe("world-title");
    expect(world?.descendants("h2")[0]?.id).toBe("world-title");
    expect(world?.descendants("p")[0]?.textContent).toBe(
      "No confirmed stories in this section this edition.",
    );
    expect(printed.map(({ id }) => id)).not.toContain("research");
  });

  it("omits hidden sections from the edition and nav in their original order", () => {
    const hidden = ["trending", "research", "forming"] as const;
    const visible = ["world", "tech"];
    expect(renderEditionSections(edition, hidden).map((el) => el.id)).toEqual(visible);
    expect(
      inspect(
        renderNav(
          ["tech"],
          renderReaderTools(false, { settings: vi.fn(), toggleTheme: vi.fn() }),
          "#research",
        ),
      )
        .descendants("a")
        .map((el) => el.href),
    ).toEqual(["#tech", "#/about"]);
  });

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
    const sections = renderEditionSections({
      ...edition,
      trending: [trending, ...supporting],
      sections: { ...edition.sections, tech: [trending, tech, ...ranked] },
    }).map(inspect);
    expect(sections.map((el) => el.id)).toEqual(["trending", "world", "tech", "forming"]);
    const [trends, world, technology, formingSection] = sections;
    expect(trends?.descendants("h3").map((el) => el.textContent)).toEqual([
      trending.headline,
      ...supporting.map((story) => story.headline),
    ]);
    expect(trends?.descendants("h3")[0]?.className).toBe("t-lead");
    expect(technology?.descendants("h3").map((el) => el.textContent)).toEqual([
      tech.headline,
      ...ranked.map((story) => story.headline),
    ]);
    expect(technology?.descendants("h3")[0]?.className).toBe("t-headline");
    expect(technology?.descendants("div").some((el) => el.className === "columns")).toBe(true);
    expect(world?.textContent).toContain("No confirmed stories in this section this edition.");
    expect(formingSection?.textContent).toContain("Reported, not yet verified");
    expect(formingSection?.descendants("h3")[0]?.className).toBe("t-brief");
    expect(formingSection?.descendants("article")).toHaveLength(1);
  });

  it("renders empty editions without adding placeholder cards", () => {
    const sections = renderEditionSections({ ...edition, trending: [], forming: [] }).map(inspect);
    expect(sections[0]?.textContent).toContain(
      "No confirmed stories in this section this edition.",
    );
    expect(sections.map(({ id }) => id)).toEqual(["world", "tech"]);
    expect(sections.at(-1)?.descendants("article")).toHaveLength(1);
  });
});

describe("reader settings", () => {
  it("renders a named sheet with one checkbox per section and synchronizes its controls", () => {
    const actions = { visible: vi.fn(), theme: vi.fn(), remember: vi.fn(), clear: vi.fn() };
    const sheet = renderSettings(actions);
    const dialog = inspect(sheet.dialog);
    expect(dialog.tag).toBe("dialog");
    expect(dialog.attributes.get("aria-labelledby")).toBe(dialog.descendants("h2")[0]?.id);
    expect(dialog.descendants("label").map((label) => label.textContent)).toEqual([
      "Top stories",
      "World News",
      "Tools & Agents",
      "Research",
      "Tech News",
      "Industry & Policy",
      "Still forming",
      "Remember my choices on this device",
    ]);
    const boxes = dialog.descendants("input");
    expect(boxes.map((input) => input.type)).toEqual(Array.from({ length: 8 }, () => "checkbox"));
    sheet.update({ consent: "allowed", hidden: ["trending"], theme: "dark" });
    expect(boxes.map((box) => box.checked)).toEqual([
      false,
      true,
      true,
      true,
      true,
      true,
      true,
      true,
    ]);
    const buttons = dialog.descendants("button");
    expect(buttons.map((button) => button.textContent)).toEqual([
      "Device",
      "Light",
      "Dark",
      "Yes",
      "No",
      "Clear my data",
      "Done",
    ]);
    expect(buttons.slice(0, 3).map((button) => button.attributes.get("aria-pressed"))).toEqual([
      "false",
      "false",
      "true",
    ]);
    boxes[0]?.change?.();
    buttons[1]?.click?.();
    boxes.at(-1)?.change?.();
    buttons[5]?.click?.();
    expect(actions.visible).toHaveBeenCalledWith("trending", false);
    expect(actions.theme).toHaveBeenCalledWith("light");
    expect(actions.remember).toHaveBeenCalledWith(true);
    expect(actions.clear).toHaveBeenCalledOnce();

    const consent = dialog
      .descendants("div")
      .find((node) => node.className.includes("storage-consent"));
    expect(consent?.hidden).toBe(true);
    sheet.update({ consent: "unanswered", hidden: [], theme: "device" });
    expect(consent?.hidden).toBe(false);
    expect(consent?.textContent).toContain("Remember your sections and theme on this device?");
    buttons[4]?.click?.();
    buttons[3]?.click?.();
    expect(actions.remember.mock.calls).toEqual([[true], [false], [true]]);
  });
});
