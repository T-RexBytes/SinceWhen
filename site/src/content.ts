import type { EditionStats, SectionId } from "./types";

// Fixed reader copy (CONTENT.md §1).
export const copy = {
  name: "Since When",
  daily: "DAILY EDITION",
  weekly: "WEEKLY EDITION",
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
  confirmed: "CONFIRMED",
  claim: "CLAIM",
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

export type EditionFrequency = "daily" | "weekly";

export const settingsCopy = {
  consent: "Remember your sections and theme on this device?",
  yes: "Yes",
  no: "No",
  sectionsHelp: "Hidden sections are removed from the front page and the menu.",
  theme: "Theme",
  device: "Device",
  remember: "Remember my choices on this device",
  rememberHelp:
    "Stores your hidden sections and theme in this browser only. Nothing is sent anywhere.",
  clear: "Clear my data",
  cleared: "Cleared",
  done: "Done",
};

export const stateCopy = {
  loading: "Loading the edition…",
  delayed: (expected: EditionFrequency, current: EditionFrequency, date: string): string =>
    `The ${expected} edition is delayed. You're reading the ${current} edition of ${date}.`,
  error: "The edition couldn't be loaded.",
  retry: "Try again",
  storyGone: "This story is no longer in the archive. Stories are kept for 7 days.",
  front: "Go to the front page",
};

export const archiveCopy = {
  date: (weekday: string, day: string): string => `${weekday}, ${day} — `,
  kinds: { daily: "Daily", weekly: "Weekly" },
  count: (n: number): string => `${numbers.format(n)} stories`,
  note: "Editions are kept for 7 days.",
};

export const aboutCopy = {
  sections: [
    [
      "WHEN IT'S PUBLISHED",
      "Since When is published once a day at 8:00 AM India time. Each build starts at 6:30 AM and is staged by 7:45 AM. On Sunday the weekly paper includes Today's news, The week and Still forming. News that breaks between editions goes into the next build.",
    ],
    [
      "WHAT IT COVERS",
      "Trending, World News, Tools & Agents, Research, Tech News, and Industry & Policy. Stories that are being reported but aren't yet verified appear at the end, under Forming.",
    ],
    [
      "THE BAR",
      "A story is printed only when two things are true. First, it has been found in at least two independent places. Second, at least one established news outlet or authoritative publication has reported it. Outlets with the same owner count as one, and a report copied from a news agency counts once, for the agency.",
      "Inside each story, a fact is marked Confirmed only when two independent sources state it, numbers included. When sources give different figures, they're shown side by side and marked Figures differ. Anything said by only one side is marked as a Claim and attributed to whoever made it.",
    ],
    [
      "WHAT IS LEFT OUT",
      "Opinion, analysis, clickbait, entertainment, tabloids, state-directed media, content farms, and posts from forums or social media. Community sites such as Hacker News and Reddit help the paper notice stories, but they are never used as sources or as proof.",
    ],
    [
      "HOW SOURCES ARE CHOSEN",
      "Sources are chosen and checked automatically. A source is used only if it's a real publication with a known owner that mainly publishes reporting. Sources that stop working or prove unreliable are removed. Every source shown under a story comes with a short note on why it was used.",
    ],
    [
      "HOW AI IS USED",
      "AI helps with three jobs: pulling facts out of articles, writing the summaries, and a final review. It never decides whether a story is true or gets printed; fixed rules do that. Every name and number in a summary must appear in the sources, or the line is removed. If the AI can't produce text that passes these checks, the story is shown with text taken directly from the sources instead. Each story says which applies.",
    ],
    [
      "HEADLINES",
      "Headlines lead with the most important confirmed fact. They never ask questions, use exclamation marks or hype, or present a claim as fact.",
    ],
  ] as const,
  thisEdition: "THIS EDITION",
  privacy: "PRIVACY",
  privacyBeforeLink:
    "No accounts, no ads, no analytics, no tracking. If you agree, your browser remembers your hidden sections and theme. That information stays on your device. See ",
  openSource: "OPEN SOURCE",
  openSourceBeforeLink: "The code behind Since When is open source under the MIT licence: ",
  repository: "github.com/t-rexbytes/SinceWhen",
};

export const removalContact = "github.com/T-RexBytes/SinceWhen/issues";

export const legalCopy = {
  updatedOn: "2026-12-06",
  lastUpdated: "Last updated ",
  policies: [
    [
      "Disclaimer",
      [
        "AUTOMATED NEWS",
        "Since When is put together automatically by software. No person selects or edits individual stories.",
      ],
      [
        "SUMMARIES CAN BE WRONG",
        "Summaries are written with the help of AI and checked by fixed rules against the original reports. These checks reduce errors but can't remove them completely. Read the linked original reports before relying on anything you read here.",
      ],
      [
        "NOT ADVICE",
        "Nothing on Since When is financial, legal, medical, investment or any other professional advice.",
      ],
      [
        "ORIGINAL REPORTING",
        "The reporting summarised here belongs to the publishers who produced it. Every story credits and links to its sources. Since When is not affiliated with, endorsed by, or acting for any outlet, company or person it mentions. Names and trademarks belong to their owners.",
      ],
      [
        "SOURCES AND LINKS",
        "Since When links to other websites. It isn't responsible for their content, availability or privacy practices.",
      ],
      [
        "AS IS",
        "Since When is provided as is, without any warranty of accuracy, completeness or availability. Editions may be delayed, and stories are kept for 7 days.",
      ],
      [
        "REMOVAL REQUESTS",
        `If you are a publisher or rights holder and want a summary or link removed, open an issue at ${removalContact}. Requests are handled promptly.`,
      ],
    ],
    [
      "Privacy Policy",
      [
        "THE SHORT VERSION",
        "Since When has no accounts, no ads, no analytics and no tracking. It doesn't collect personal information.",
      ],
      [
        "WHAT IS STORED, AND WHERE",
        "Nothing is stored unless you agree. If you choose Yes on the consent line or turn on Remember my choices on this device in Settings, your browser stores these choices on your device:",
        ["the sections you've hidden", "your theme (device, light or dark)"],
        "They are kept in your browser's local storage, not in cookies. They are never sent to Since When or to anyone else; the site reads them only inside your browser.",
      ],
      [
        "HOW TO CLEAR IT",
        "Open Settings and choose Clear my data, or clear this site's data in your browser settings.",
      ],
      [
        "WHAT IS NOT USED",
        "No cookies, analytics, advertising, tracking pixels, social media widgets, third-party fonts or third-party scripts.",
      ],
      [
        "AI PROVIDERS",
        "When editions are put together, published news text is sent to AI services to help write summaries. Nothing about readers is ever sent to them.",
      ],
      [
        "HOSTING",
        "The site is served by Cloudflare Pages, with a copy on GitHub Pages. Like any web host, they may keep standard technical logs of requests (such as IP addresses and times) under their own privacy policies. Since When doesn't receive or use those logs.",
      ],
      [
        "CHILDREN",
        "Since When doesn't knowingly collect information from anyone, including children.",
      ],
      ["CHANGES", 'If this policy changes, the "Last updated" date above changes too.'],
      ["CONTACT", removalContact],
    ],
    [
      "AI policy",
      [
        "WHAT AI DOES",
        [
          "Pulls facts and figures out of source articles",
          "Writes headlines, bullets and summaries from those facts",
          "Gives a second review of each summary's wording",
        ],
      ],
      [
        "WHAT AI NEVER DOES",
        [
          "Decide whether a story is printed (fixed rules do)",
          "Decide whether a fact is confirmed (fixed rules count the sources)",
          "Add information that isn't in the sources",
        ],
      ],
      [
        "HOW IT'S CHECKED",
        "Every name and number in a summary must appear in the story's sources, or the line is removed. Claims made by only one side must be attributed. The final review uses a different AI service from the one that wrote the summary. If a summary still fails, the story uses text taken directly from its sources.",
      ],
      [
        "DISCLOSURE",
        "Every story says whether its text was written by AI and checked, or taken directly from the sources.",
      ],
      [
        "THE CODE",
        "Since When's code was written with AI assistance under the direction of its owner, Sourish Panda.",
      ],
    ],
  ] as const,
};

export const storyCopy = {
  firstSeen: "First seen ",
  updated: "Updated ",
  independentSources: (n: number): string => `${String(n)} independent sources`,
  what: "WHAT IT IS",
  why: "WHY IT MATTERS",
  numbers: "KEY NUMBERS",
  claimed: "CLAIMED",
  timeline: "TIMELINE",
  sources: "SOURCES",
  claimedBy: (name: string): string => `(claimed by ${name})`,
  numberColumns: ["What", "Value", "Label", "Source"],
  disclosure: {
    ai: "Written by AI from the sources above and checked against them.",
    plain: "Text taken directly from the sources.",
  },
  next: (section: string, headline: string): string => `Next in ${section}: ${headline}`,
  back: "Back to the front page",
  copy: "Copy link",
  copied: "Copied",
  copyFailed: "Could not copy the link.",
};

export const sectionNames = {
  world: { nav: "World", title: "WORLD NEWS", name: "World News" },
  tools_agents: { nav: "Tools & Agents", title: "TOOLS & AGENTS", name: "Tools & Agents" },
  research: { nav: "Research", title: "RESEARCH", name: "Research" },
  tech: { nav: "Tech", title: "TECH NEWS", name: "Tech News" },
  industry_policy: {
    nav: "Industry & Policy",
    title: "INDUSTRY & POLICY",
    name: "Industry & Policy",
  },
} satisfies Record<SectionId, { nav: string; title: string; name: string }>;

export const sectionOrder = [
  "world",
  "tools_agents",
  "research",
  "tech",
  "industry_policy",
] as const;
export const sectionLinks = [
  { id: "trending", nav: "Trending", title: "TRENDING", name: "Trending" },
  ...sectionOrder.map((id) => ({ id, ...sectionNames[id] })),
  { id: "forming", nav: "Forming", title: copy.forming, name: "Forming" },
] as const;

const numbers = new Intl.NumberFormat("en-IN");

function runCounts(stats: EditionStats): string[] {
  return [
    `${numbers.format(stats.items_collected)} items read`,
    `${numbers.format(stats.stories_found)} stories found`,
    `${numbers.format(stats.printed)} printed`,
    `${numbers.format(stats.forming)} forming`,
  ];
}

export function aboutStats(stats: EditionStats): string {
  const unreachable =
    stats.sources_unreachable > 0
      ? `, ${numbers.format(stats.sources_unreachable)} unreachable`
      : "";
  return [
    ...runCounts(stats),
    `${numbers.format(stats.sources_ok)} sources reached${unreachable}.`,
  ].join(copy.separator);
}

export function footerStats(stats: EditionStats): string {
  const lines = runCounts(stats);
  if (stats.sources_unreachable > 0) {
    const noun = stats.sources_unreachable === 1 ? "source" : "sources";
    lines.push(`${numbers.format(stats.sources_unreachable)} ${noun} unreachable`);
  }
  return `This edition: ${lines.join(copy.separator)}`;
}
