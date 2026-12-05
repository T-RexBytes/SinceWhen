# Since When — Project Idea

> A free, fully automated, daily newspaper that prints only what can be checked.

This document holds the complete idea for Since When: what it is, why it exists, what it prints, the rules for printing it, and how each edition is made. It does not cover visual design (theme, colours, fonts, layout), which is decided separately, or the technology stack, which is chosen during the build phase.

---

## 1. Why it exists

- The internet is full of false and hyped claims, and checking each one by hand takes time most people don't have.
- What's worth knowing is scattered across many places (Hacker News, Reddit, X, blogs, news sites, social feeds). Keeping up means scrolling and searching manually every day.
- Reading full articles often takes too long. Most of the time an accurate overview is enough, with the original sources one tap away for anyone who wants to go deeper.

Since When does the searching, checking and summarising automatically and keeps only what holds up. The reader just reads.

## 2. Who it is for

- **First and foremost: the author's own daily use.**
- **Then: anyone who wants to read it.** The site is public, needs no sign-up, and everyone reads the same paper.
- **Also:** a portfolio and CV project that shows a complete, autonomous, verification-first system.

## 3. Core principles

1. **Only what can be checked gets printed.** Anything that doesn't meet the bar is either left out or clearly marked unconfirmed.
2. **Every claim shows how strong it is.** Confirmed facts, one-sided claims and disputed figures are labelled differently.
3. **Every story shows its sources.** Readers can always go to the original.
4. **Numbers over words.** Real, sourced figures count for more than claims made only in words.
5. **Sharp, honest language.** Headlines are specific and attention-worthy; nothing is hyped, loaded or clickbait.
6. **Fully autonomous.** It runs by itself, on time, whether or not the author's computer or internet is on.
7. **₹0 cost, permanently**, without lowering quality.
8. **No accounts.** Reading needs nothing from the reader.

## 4. Schedule

- **One paper a day at exactly 8:00 AM IST.** Sunday's paper is weekly and takes the same slot. A second daily build is deferred and can return through configuration.
- Each edition is built **ahead of time** and **released exactly on the hour**. Scheduled jobs can start late, so the work must already be finished when the publish time arrives.
- Something new happening between editions does not trigger an extra run. It appears in the next scheduled edition.

## 5. Sections

The sections are fixed and the same for every reader.

| Section | What it covers |
|---|---|
| **Trending** | The 5 most important stories across all sections. They lead the front page. |
| **World News** | Major events happening around the world. |
| **Tools & Agents** | New tools, AI agents, plugins, skills and meaningful updates to them. |
| **Research** | New findings worth knowing about, always with the paper or original source attached. |
| **Tech News** | What tech companies did or shipped: launches, product moves, outages, ongoing tech stories. |
| **Industry & Policy** | The money and rules side: companies' finances, funding, deals, regulation, lawsuits, courts. |
| **Forming** | Stories that haven't met the bar yet but could become something big. Clearly marked unconfirmed. Always last. |

**Boundary between Tech News and Industry & Policy:** what a company *did or shipped* goes to Tech News. *Money, deals, laws and courts* go to Industry & Policy.

## 6. The bar: what gets printed

### 6.1 Found, then verified
A story reaches the paper only if it passes both stages:

1. **Found:** the story shows up in **two or more independent places**.
2. **Verified:** it is then checked against **established news outlets**, or against **sites that are authoritative and reliable** for that kind of claim.

A story that is found but not verified goes to **Forming**.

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
- The **5 most important stories** go to **Trending** on the front page.
- **Every section is ranked on its own**, so a story that matters in its field is printed even if it isn't front-page news.

### 6.7 Parked for a later update
Big news outlets rarely cover a new plugin, a skill update or a fresh paper. Whether **Tools & Agents** and **Research** should accept **official primary sources** (release notes, official docs, the repository, the paper itself) as verification is **deliberately parked** and will be revisited in a later update. Until then, **the same strict rule applies to every section.**

## 7. Sources

- **Only legitimate sources are used:** established news outlets, reputable articles, and authoritative sites. Not random subreddit threads or social posts.
- **The system chooses the sources itself.** Nobody curates a list by hand, and readers don't pick sources.
- **Every source used comes with a one-line reason it was chosen** and a link to the original.
- **English only.**

## 8. What a story looks like

### 8.1 The card (in the edition)
- **Headline:** short, plain, crisp.
- **Three short bullets:** the key points, enough to make the reader want to open it.
- **Source count:** how many independent sources back it.
- **Status:** *new*, or *update* to an earlier story.

### 8.2 Read more (the full brief)
One story is built from many sources into one complete overview:

1. **What it is:** plain explanation.
2. **Why it matters.**
3. **Key numbers:** each labelled *confirmed*, *claim*, or *figures differ*, with its source.
4. **Confirmed vs claimed:** what is established and what is one-sided.
5. **Timeline:** for stories that are updates, what happened before and what changed.
6. **Sources:** every source, with its one-line reason and a link, for anyone who wants to read the original.

**One event = one story.** For example, a major new model release gets one story built from all the sources covering it, not several separate stories.

## 9. Continuity between editions

- A story carries over to later editions **only if it is important**: it was in Trending or ranked near the top of its section.
- When an important story has **real new facts**, an update is **always** printed. It is marked as an update and linked to the earlier version, with the timeline extended.
- Minor stories do not carry over.

## 10. The front page

1. **Since your last visit:** what's new or updated since the reader last came (only for readers who allowed device storage).
2. **Trending:** the top 5 stories.
3. **The sections:** World News, Tools & Agents, Research, Tech News, Industry & Policy, each ranked separately.
4. **Forming:** unconfirmed stories that could become big, at the very end.

## 11. How an edition is made (the automation, step by step)

Before every edition, without anyone doing anything:

1. **Wake up on schedule**, early enough to finish before the publish time.
2. **Collect:** gather recent items from many legitimate sources across all sections.
3. **Filter:** drop opinion, analysis, clickbait, entertainment, tabloids, state-directed media, content farms and forum threads.
4. **Group:** cluster items that describe the same event into one candidate story.
5. **Count independence:** merge same-owner outlets and republished copies so each counts once.
6. **Check the bar:**
   - Found in 2+ independent places?
   - Verified by established outlets or authoritative sites?
   - Passes → printed in its section. Fails → Forming.
7. **Extract facts and figures:** mark each as confirmed (2 independent sources), claim (one side), or figures differ (sources disagree).
8. **Connect to earlier editions:** if a story continues an important earlier story with real new facts, mark it as an update, link it, and extend its timeline.
9. **Rank:** pick the top 5 for Trending, then rank each section on its own.
10. **Write:** produce the headline, three bullets and full brief from the collected sources only.
11. **Check the writing:** treat AI-written text as untrusted (see §12) and re-check it against the sources.
12. **Assemble the edition:** front page, sections, Forming, and every story's brief and sources.
13. **Publish exactly at 8:00 AM IST.**
14. **Keep history:** store the edition so later editions can link back to it and continue its stories.

If a source can't be reached, the run carries on without it. If something important fails, a late or thin edition is better than a wrong one.

## 12. The AI's role and its limits

The AI is a helper that is **never trusted on its own**:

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
  - **Read stories:** which stories they've already read.
  - **Last visit:** powers "Since your last visit".
  - **Theme:** light or dark.
- Nothing is stored unless the reader allows it.
- Readers can hide sections. They **cannot** choose topics or sources; those are fixed.

## 14. Delivery

- **A website**, installable on a phone.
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

## 17. Parked for later updates

- Whether official primary sources count as verification for **Tools & Agents** and **Research** (§6.7).
- An optional short reminder ("Today's edition is out") through another channel.

## 18. Decided separately

- **Visual design:** theme, colour scheme, fonts, page layout, section styling.
- **Technology:** hosting, scheduling, AI providers and tools, all chosen in the build phase within the ₹0 rule.
