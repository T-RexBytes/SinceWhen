# Since When — Project Idea

> A free, fully automated, daily newspaper that prints only what can be checked.

Since When has been public since 7 December 2026. Its live paper uses plain text from its evidence sources. AI writing is available only in private dry runs. The product rules below include requirements marked **not built yet**.

---

## 1. Why it exists

- The internet is full of false and hyped claims, and checking each one by hand takes time most people don't have.
- What's worth knowing is scattered across many places (Hacker News, Reddit, X, blogs, news sites, social feeds). Keeping up means scrolling and searching manually every day.
- Reading full articles often takes too long. Most of the time an accurate overview is enough, with the original sources one tap away for anyone who wants to go deeper.

Since When collects and checks reports automatically. It uses a checked headline from an outlet and adds sentences from the sources when they pass the checks.

## 2. Who it is for

- **First and foremost: the author's own daily use.**
- **Then: anyone who wants to read it.** The site is public, needs no sign-up, and everyone reads the same paper.
- **Also:** a portfolio and CV project that shows a complete, autonomous, verification-first system.

## 3. Core principles

1. **Only what can be checked gets printed.** Anything that doesn't meet the bar is either left out or clearly marked unconfirmed.
2. **Show how strong each fact is.** The fact labels are Confirmed, Claim and Figures differ. Labelled fact extraction runs in private AI dry runs. The live plain build does not extract a fact list.
3. **Every story shows its sources.** Readers can always go to the original.
4. **Numbers over words.** Real, sourced figures count for more than claims made only in words.
5. **Sharp, honest language.** Headlines are specific and attention-worthy; nothing is hyped, loaded or clickbait.
6. **Fully autonomous.** It runs by itself, on time, whether or not the author's computer or internet is on.
7. **₹0 cost, permanently**, without lowering quality.
8. **No accounts.** Reading needs nothing from the reader.

## 4. Schedule

- **One paper a day at 8:00 AM IST.** Sunday uses the same slot and the Weekly Edition masthead. Its week recap and three-part layout are **not built yet**.
- The build is scheduled to start at 6:30 AM IST and has a staging target of 7:45 AM IST. The site holds a staged edition until 8:00 AM IST. A late build can still publish.
- Something new happening between editions does not trigger an extra run. It appears in the next scheduled edition.

## 5. Sections

The sections are fixed and the same for every reader.

| Section | What it covers |
|---|---|
| **Trending** | Up to 5 stories from across the sections. They lead the front page. |
| **World News** | Major events happening around the world. |
| **Tools & Agents** | New tools, AI agents, plugins, skills and meaningful updates to them. |
| **Research** | New findings worth knowing about. The original research source is required by the product idea. Attaching it in every case is **not built yet**. The current paper links its evidence reports. |
| **Tech News** | What tech companies did or shipped: launches, product moves, outages, ongoing tech stories. |
| **Industry & Policy** | The money and rules side: companies' finances, funding, deals, regulation, lawsuits, courts. |
| **Forming** | Up to 5 unconfirmed stories with a passing evidence headline. Always last. |

**Boundary between Tech News and Industry & Policy.** What a company did or shipped goes to Tech News. Money, deals, laws and courts go to Industry & Policy. When Tech News and Industry & Policy keywords both match, Industry & Policy takes precedence. A Tech News keyword match also takes precedence over Tools & Agents. The editor uses feed section hints and evidence to resolve choices. General or business coverage alone cannot send a story to Tech News or Tools & Agents on generic words without a tech topic.

## 6. The bar: what gets printed

### 6.1 Found, then verified
A story prints when it is found in **two independent places**, at least one of them an evidence outlet (FR-BAR-01). A discovery source can count as a place. Discovery sources never verify stories or confirm facts.

Candidates below the implemented bar go to **Forming**. Only candidates with usable evidence text can appear there.

### 6.2 What is always left out
Opinion, analysis, clickbait, entertainment, tabloids, state-directed media, content farms, and random forum or social media threads. They never count as sources, and they never crowd out the news.

### 6.3 Independence
- Outlets with the same owner count as one source.
- A copy of the same report republished elsewhere counts once, for the original.

### 6.4 Facts, figures and claims
- **Confirmed:** a fact, numbers included, is shown as confirmed only when **two independent sources** state it.
- **Figures differ:** when sources give different numbers, they are shown side by side, each with its source.
- **Claim:** anything stated by only one side is labelled a claim and is never presented as fact.

### 6.5 Headlines
**Sharp, and never false.** Lead with the most newsworthy concrete fact, use an active verb and specific names, and include a number when it is confirmed. Never: questions, exclamation marks, loaded or hype words ("shocking", "game-changing", "destroys"), a claim written as fact (one-sided statements are attributed: "…, Amazon says"), or any word the sources don't support.

### 6.6 Ranking
- Up to **5 stories** go to **Trending**. Their cards show their section names. They appear once on the page.
- Each remaining section has up to **8** stories, ranked within the section. Empty sections stay visible. The editor never pads the paper.

### 6.7 Official primary sources
Treating official primary sources as verification for **Tools & Agents** or **Research** is an undecided owner question. The same rule applies to every section today. Official company blogs are discovery sources.

## 7. Sources

- **Only legitimate sources are used:** established news outlets, reputable articles, and authoritative sites. Not random subreddit threads or social posts.
- Setup checks the entries in a configured seed list. Automatic source maintenance is a requirement and is **not built yet**. Readers cannot choose sources.
- Every listed source has an original link and a short reason. Plain stories use “Report from {{outlet}}”.
- **English only.**

## 8. What a story looks like

### 8.1 The card (in the edition)
- **Headline:** short, plain, crisp.
- **Bullets:** 0 to 3 checked source sentences in the live paper. Each is one sentence of at most 140 characters. AI drafts require exactly 3 bullets.
- **Source count:** how many independent sources back it.
- **Status:** the live build marks printed stories *New*. Linked *Updates* are **not built yet**.

### 8.2 Read more (the full brief)
In the live paper, a headline and evidence links are enough if the headline passes all seven checks. A number in a plain headline needs agreement from two independent evidence outlets for the same quantity. A short *What it is* brief appears when 30 to 60 words of checked source sentences are available. The story page does not show the card bullets. It always links the evidence.

The full brief requirements are:

1. **What it is:** plain explanation.
2. **Why it matters.**
3. **Key numbers:** each labelled *confirmed*, *claim*, or *figures differ*, with its source.
4. **Confirmed vs claimed:** what is established and what is one-sided.
5. **Timeline:** for stories that are updates, what happened before and what changed.
6. **Sources:** every source, with its one-line reason and a link, for anyone who wants to read the original.

**One event = one story.** For example, a major new model release gets one story built from all the sources covering it, not several separate stories.

## 9. Continuity between editions

Live continuity is **not built yet**. The build does not match current stories to Story Memory. The owner requires a previously printed story to have a new number or name reported by two independent outlets before it can print again without AI.

- A story carries over to later editions **only if it is important**: it was in Trending or ranked near the top of its section.
- When an important story has **real new facts**, an update is **always** printed. It is marked as an update and linked to the earlier version, with the timeline extended.
- Minor stories do not carry over.

## 10. The front page

1. **Since your last visit:** a requirement for readers who allow device storage. **Not built yet.**
2. **Trending:** up to 5 stories.
3. **The sections:** World News, Tools & Agents, Research, Tech News, Industry & Policy, each ranked separately.
4. **Forming:** unconfirmed stories that could become big, at the very end.

## 11. How an edition is made (the automation, step by step)

1. Start on the scheduled timer.
2. Collect recent items, apply the exclusion rules and group reports about the same event.
3. Merge same-owner and copied reports, then apply the verifier's rule in §6.1.
4. Check evidence headlines and source sentences. Skip candidates without a passing headline.
5. Rank and place the cards. Assemble the edition and archive it.
6. Serve the staged edition from 8:00 AM IST and retain past editions for seven days.

If a source can't be reached, the run carries on without it. If something important fails, a late or thin edition is better than a wrong one.

## 12. The AI's role and its limits

AI is off in live editions. The private dry-run path extracts facts, writes drafts and checks them. It requires owner approval of a sample before any AI text can go live. The following limits apply:

- It writes headlines, bullets and briefs **only from the collected sources**.
- **Any line containing a name or number not found in the sources is thrown out.**
- **It cannot invent stories, add facts, or decide on its own that a story is true.** Only the bar in §6 decides what is printed.
- Confirmed facts are re-checked against the original sources before publishing.
- Headlines must follow the headline rule (§6.5).
- No reader information is ever sent to any AI.

## 13. Readers and privacy

- **No accounts, no sign-up, no ads, no tracking.**
- Readers can **opt in** to device storage (kept in their browser, never sent anywhere) that remembers:
  - **Their taste:** sections they've hidden.
  - **Theme:** light or dark.
- Remembering read stories and the last visit is required for “Since your last visit” and is **not built yet**.
- Nothing is stored unless the reader allows it.
- Readers can hide sections. They **cannot** choose topics or sources; those are fixed.

## 14. Delivery

- **A website.** Phone installation and offline reading are requirements and are **not built yet**.
- No email, no bots, no notifications in v1.

## 15. Cost

- **₹0, permanently.** No monthly or yearly payments of any kind.
- **No custom domain** (domains cost money every year). The site uses a free subdomain.
- Quality is protected through careful use of free tiers, with backups when a free service is unavailable or limited. That is a requirement for the build phase, not a reason to lower quality.

## 16. Not in v1

- Accounts or sign-up
- Readers choosing their own topics or sources
- Email, bot or push delivery
- Scraping X or Instagram
- Languages other than English
- Any paid service, domain or plan

## 17. Owner decisions left open

- Whether official primary sources count as verification for **Tools & Agents** and **Research** (§6.7).
- An optional short reminder ("Today's edition is out") through another channel.

## 18. Related documents

- `Theme.md` covers the visual design.
- `Architecture.md` covers hosting, scheduling, providers and tools.
