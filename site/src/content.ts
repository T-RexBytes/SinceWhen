import type { EditionStats, SectionId } from "./types";

// Fixed reader copy for the front page (CONTENT.md §1).
export const copy = {
  name: "Since When",
  morning: "MORNING EDITION",
  evening: "EVENING EDITION",
  past: "PAST EDITION",
  nextEditionToday: "Next edition today at ",
  nextEditionTomorrow: "Next edition tomorrow at ",
  todaysEdition: "Go to today's edition",
  settings: "Settings",
  dark: "Dark",
  light: "Light",
  skip: "Skip to the news",
  navLabel: "Sections",
  formingSubtitle: "Reported, not yet verified",
  empty: "No confirmed stories in this section this edition.",
  new: "NEW",
  update: "UPDATE",
  figuresDiffer: "FIGURES DIFFER",
  forming: "FORMING",
  separator: " · ",
  justNow: "Just now",
  minutesAgo: (n: number): string => `${String(n)}m ago`,
  hoursAgo: (n: number): string => `${String(n)}h ago`,
  yesterday: (time: string): string => `Yesterday, ${time}`,
  sources: (n: number): string => (n === 1 ? "1 source" : `${String(n)} sources`),
  about: "How this paper is made",
  archive: "Past editions",
  legal: "Disclaimer & Privacy",
  privacy: "No accounts, ads or tracking.",
  originals: "Original reporting belongs to its publishers. Every story links to its sources.",
};

export const sectionNames = {
  world: { nav: "World", title: "WORLD NEWS" },
  tools_agents: { nav: "Tools & Agents", title: "TOOLS & AGENTS" },
  research: { nav: "Research", title: "RESEARCH" },
  tech: { nav: "Tech", title: "TECH NEWS" },
  industry_policy: { nav: "Industry & Policy", title: "INDUSTRY & POLICY" },
} satisfies Record<SectionId, { nav: string; title: string }>;

export const sectionOrder = [
  "world",
  "tools_agents",
  "research",
  "tech",
  "industry_policy",
] as const;
export const sectionLinks = [
  { id: "trending", nav: "Trending", title: "TRENDING" },
  ...sectionOrder.map((id) => ({ id, ...sectionNames[id] })),
  { id: "forming", nav: "Forming", title: copy.forming },
] as const;

const numbers = new Intl.NumberFormat("en-IN");

export function footerStats(stats: EditionStats): string {
  const lines = [
    `This edition: ${numbers.format(stats.items_collected)} items read`,
    `${numbers.format(stats.stories_found)} stories found`,
    `${numbers.format(stats.printed)} printed`,
    `${numbers.format(stats.forming)} forming`,
  ];
  if (stats.sources_unreachable > 0) {
    const noun = stats.sources_unreachable === 1 ? "source" : "sources";
    lines.push(`${numbers.format(stats.sources_unreachable)} ${noun} unreachable`);
  }
  return lines.join(copy.separator);
}
