# Since When — Site Content

Every piece of fixed text on the site, word for word. The site must use this text exactly (T-M3-06). Changes happen here first, then in code.

- `{{…}}` = filled in from edition data or config at render time.
- Style follows `PROMPTS.md` §0.3 (British spelling, plain, no hype).

> **Note for the owner:** the Disclaimer and Privacy Policy below are written to meet PRD FR-LEG-01/02 for a no-tracking, no-account static site. They are a sound starting point, not legal advice. If Since When grows or starts collecting anything new, have them reviewed.

---

## 1. Global strings

| Key | Text |
|---|---|
| `site.name` | Since When |
| `site.motto` | Checked news, once a day |
| `site.description` (meta) | A daily newspaper of AI, tools, research, tech, industry and world news. Printed only when independent sources confirm it. |
| `edition.daily` | Daily Edition |
| `edition.weekly` | Weekly Edition |
| `edition.past` | Past Edition |
| `edition.line` | Tagline on the left, {{WEEKDAY}}, {{D MONTH YYYY}} in the middle, {{EDITION}} and Free on the right |
| `edition.price` | Free |
| `edition.next` | Next edition tomorrow, {{TIMESTAMP}} |
| `edition.next` (before the day's release) | Next edition today, {{TIMESTAMP}} |
| `edition.today_link` | Go to today's edition |
| `nav.trending` | Top stories |
| `nav.world` | World |
| `nav.tools_agents` | Tools & Agents |
| `nav.research` | Research |
| `nav.tech` | Tech |
| `nav.industry_policy` | Industry & Policy |
| `nav.forming` | Still forming |
| `nav.about` | About |
| `nav.scroll` | Scroll for more |
| `button.settings` | Settings |
| `button.dark` | Dark |
| `button.light` | Light |
| `skip` | Skip to the news |

### 1.1 Section titles (as shown above each section)
Top stories · World News · Tools & Agents · Research · Tech News · Industry & Policy · Still forming

| Key | Text |
|---|---|
| `forming.subtitle` | Reported, not yet verified |
| `top.in_brief` | In brief |
| `top.other_reports` | How others reported it |
| `weekly.today` | Today |
| `weekly.week` | The week |
| `weekly.forming` | Still forming |
| `section.empty` | No confirmed stories in this section this edition. |

### 1.2 Labels
UPDATE · CONFIRMED · CLAIM · FIGURES DIFFER · FORMING · READ

### 1.3 Card and story meta
| Key | Text |
|---|---|
| `meta.outlets` | From {{first}}, From {{first}} and {{second}}, or From {{first}}, {{second}} and {{N}} more |
| `meta.time` | {{D Mon, H:MM AM/PM}} IST, for example 7 Dec, 11:58 PM IST |
| `story.meta` | {{OUTLETS}} · First seen {{TIMESTAMP}} · Updated {{TIMESTAMP}} · {{N}} independent sources |
| `story.no_summary` | We could not summarise this story. Read the full reports below. |
| `story.numbers` | KEY NUMBERS |
| `story.confirmed` | CONFIRMED |
| `story.claimed` | CLAIMED |
| `story.timeline` | TIMELINE |
| `story.sources` | Read the full reports |
| `story.claimed_by` | (claimed by {{X}}) |
| `story.numbers.cols` | What · Value · Label · Source |
| `story.disclosure.ai` | Written by AI from the sources above and checked against them. |
| `story.disclosure.plain` | Text taken directly from the sources. |
| `story.next` | Next in {{Section}}: {{Headline}} |
| `story.back` | Back to the front page |
| `story.copy` | Copy link |
| `story.copied` | Copied |
| `story.copy_failed` | Could not copy the link. |

In `story.next`, use the full section name in title case, such as Tech News.

### 1.4 Since your last visit
| Key | Text |
|---|---|
| `since.line` | Since your last visit: {{N new}} and {{M updates}} since {{Weekday}}, {{H:MM AM/PM}} |
| (variants) | "1 new", "1 update"; omit a part when it's 0 ("3 new since…") |
| `since.show` | Show |
| `since.hide` | Hide |

### 1.5 Footer
| Key | Text |
|---|---|
| `footer.stats` | This edition: {{items}} items read · {{found}} stories found · {{printed}} printed · {{forming}} forming{{ · N source(s) unreachable}} |
| `footer.links` | How this paper is made · Past editions · Disclaimer & Privacy |
| `footer.note` | No accounts, ads or tracking. |
| `footer.originals` | Original reporting belongs to its publishers. Every story links to its sources. |

---

## 2. Storage consent and Settings

The consent question appears in Settings.

| Key | Text |
|---|---|
| `consent.line` | Remember your sections and theme on this device? |
| `consent.yes` | Yes |
| `consent.no` | No |
| `settings.title` | Settings |
| `settings.sections` | Sections |
| `settings.sections.help` | Hidden sections are removed from the front page and the menu. |
| `settings.theme` | Theme |
| `settings.theme.options` | Device · Light · Dark |
| `settings.remember` | Remember my choices on this device |
| `settings.remember.help` | Stores your hidden sections and theme in this browser only. Nothing is sent anywhere. |
| `settings.clear` | Clear my data |
| `settings.cleared` | Cleared |
| `settings.done` | Done |

---

## 3. States

| Key | Text |
|---|---|
| `state.loading` | Loading the edition… |
| `state.delayed` | The {{daily/weekly}} edition is delayed. You're reading the {{daily/weekly}} edition of {{D Month}}. |
| `state.offline` | You're offline. Showing the edition from {{H:MM AM/PM}}, {{D Month}}. |
| `state.error` | The edition couldn't be loaded. |
| `state.retry` | Try again |
| `state.story_gone` | This story is no longer in the archive. Stories are kept for 7 days. |
| `state.story_gone.link` | Go to the front page |

---

## 4. Past editions page

| Key | Text |
|---|---|
| `editions.title` | Past editions |
| `editions.row` | {{TIMESTAMP}} · {{Daily/Weekly}} · {{N}} stories |
| `editions.note` | Editions are kept for 7 days. |

---

## 5. How this paper is made (`#/about`)

**Title:** How this paper is made

**WHEN IT'S PUBLISHED**
Since When is published once a day at 8:00 AM India time. Each build starts at 6:30 AM and is staged by 7:45 AM. Sunday's paper is the Weekly Edition. News that breaks between editions goes into the next build.

**WHAT IT COVERS**
Top stories come first, followed by World News, Tools & Agents, Research, Tech News, and Industry & Policy when there are stories to print. Stories that are being reported but aren't yet verified appear at the end, under Still forming.

**THE BAR**
A story is printed only when two things are true. First, it has been found in at least two independent places. Second, at least one established news outlet or authoritative publication has reported it. Outlets with the same owner count as one, and a report copied from a news agency counts once, for the agency.

Inside each story, a fact is marked **Confirmed** only when two independent sources state it, numbers included. When sources give different figures, they're shown side by side and marked **Figures differ**. Anything said by only one side is marked as a **Claim** and attributed to whoever made it.

**WHAT IS LEFT OUT**
Opinion, analysis, clickbait, entertainment, tabloids, state-directed media, content farms, and posts from forums or social media. Community sites such as Hacker News and Reddit help the paper notice stories, but they are never used as sources or as proof.

**HOW SOURCES ARE CHOSEN**
Sources are chosen and checked automatically. A source is used only if it's a real publication with a known owner that mainly publishes reporting. Sources that stop working or prove unreliable are removed. Where available, we publish a short note on why a report was used.

**HOW AI IS USED**
AI helps with three jobs: pulling facts out of articles, writing the summaries, and a final review. It never decides whether a story is true or gets printed; fixed rules do that. Every name and number in a summary must appear in the sources, or the line is removed. If the AI can't produce text that passes these checks, the story is shown with text taken directly from the sources instead. Each story says which applies.

**HEADLINES**
Headlines lead with the most important confirmed fact. They never ask questions, use exclamation marks or hype, or present a claim as fact.

**THIS EDITION**
{{items}} items read · {{found}} stories found · {{printed}} printed · {{forming}} forming · {{N}} sources reached{{, M unreachable}}.

**PRIVACY**
No accounts, no ads, no analytics, no tracking. If you agree, your browser remembers your hidden sections and theme. That information stays on your device. See Disclaimer & Privacy.

**OPEN SOURCE**
The code behind Since When is open source under the MIT licence: github.com/t-rexbytes/SinceWhen

---

## 6. Disclaimer & Privacy (`#/legal`)

**Title:** Disclaimer & Privacy
**Subtitle:** Last updated {{D Month YYYY}}

### 6.1 Disclaimer

**AUTOMATED NEWS**
Since When is put together automatically by software. No person selects or edits individual stories.

**SUMMARIES CAN BE WRONG**
Summaries are written with the help of AI and checked by fixed rules against the original reports. These checks reduce errors but can't remove them completely. Read the linked original reports before relying on anything you read here.

**NOT ADVICE**
Nothing on Since When is financial, legal, medical, investment or any other professional advice.

**ORIGINAL REPORTING**
The reporting summarised here belongs to the publishers who produced it. Every story credits and links to its sources. Since When is not affiliated with, endorsed by, or acting for any outlet, company or person it mentions. Names and trademarks belong to their owners.

**SOURCES AND LINKS**
Since When links to other websites. It isn't responsible for their content, availability or privacy practices.

**AS IS**
Since When is provided as is, without any warranty of accuracy, completeness or availability. Editions may be delayed, and stories are kept for 7 days.

**REMOVAL REQUESTS**
If you are a publisher or rights holder and want a summary or link removed, open an issue at github.com/T-RexBytes/SinceWhen/issues. Requests are handled promptly.

### 6.2 Privacy Policy

**THE SHORT VERSION**
Since When has no accounts, no ads, no analytics and no tracking. It doesn't collect personal information.

**WHAT IS STORED, AND WHERE**
Nothing is stored unless you agree. If you choose **Yes** or turn on **Remember my choices on this device** in Settings, your browser stores these choices on your device:
- the sections you've hidden
- your theme (device, light or dark)

They are kept in your browser's local storage, not in cookies. They are never sent to Since When or to anyone else; the site reads them only inside your browser.

**HOW TO CLEAR IT**
Open Settings and choose **Clear my data**, or clear this site's data in your browser settings.

**WHAT IS NOT USED**
No cookies, analytics, advertising, tracking pixels, social media widgets, third-party fonts or third-party scripts.

**AI PROVIDERS**
When editions are put together, published news text is sent to AI services to help write summaries. Nothing about readers is ever sent to them.

**HOSTING**
The site is served by Cloudflare Pages, with a copy on GitHub Pages. Like any web host, they may keep standard technical logs of requests (such as IP addresses and times) under their own privacy policies. Since When doesn't receive or use those logs.

**CHILDREN**
Since When doesn't knowingly collect information from anyone, including children.

**CHANGES**
If this policy changes, the "Last updated" date above changes too.

**CONTACT**
github.com/T-RexBytes/SinceWhen/issues

### 6.3 AI policy

**WHAT AI DOES**
- Pulls facts and figures out of source articles
- Writes headlines, bullets and summaries from those facts
- Gives a second review of each summary's wording

**WHAT AI NEVER DOES**
- Decide whether a story is printed (fixed rules do)
- Decide whether a fact is confirmed (fixed rules count the sources)
- Add information that isn't in the sources

**HOW IT'S CHECKED**
Every name and number in a summary must appear in the story's sources, or the line is removed. Claims made by only one side must be attributed. The final review uses a different AI service from the one that wrote the summary. If a summary still fails, the story uses text taken directly from its sources.

**DISCLOSURE**
Every story says whether its text was written by AI and checked, or taken directly from the sources.

**THE CODE**
Since When's code was written with AI assistance under the direction of its owner, Sourish Panda.

---

## 7. Site address (closes OPEN-02)

| Host | Address |
|---|---|
| Main site: Cloudflare Pages project `since-when` | `https://since-when.pages.dev` |
| Mirror: GitHub Pages (Actions source) | `https://t-rexbytes.github.io/SinceWhen/` |

Both serve the same site. The fetcher's contact URL (`config/fetch.yaml`) points at the main site's About page.
