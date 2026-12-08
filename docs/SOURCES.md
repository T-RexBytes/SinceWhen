# Since When — Starting Sources

The starting list in `config/seed_sources.yaml` has 93 entries. Seven are disabled. The 86 enabled entries are:

| Role | Feed entries | API entries | Page entries | Total |
|---|---|---|---|---|
| Evidence | 62 | 0 | 0 | 62 |
| Discovery | 19 | 4 | 1 | 24 |
| Total | 81 | 4 | 1 | 86 |

The 62 evidence feed entries represent 46 outlet names. Sixteen are extra section feeds. There are 63 feed hints across both roles. In the local copy of the published data registry dated 2026-12-08, setup had recorded 70 feed URLs: 58 evidence and 12 discovery. Eleven feed entries had failed setup and had no URL. The other five entries use APIs or a page. These are snapshot counts. Reachability can change on each run.

A build runs Source Steward setup when the registry is missing, its newest entry is more than seven days old, or an enabled seed ID is missing. Setup records failed feeds under their seed IDs. A rejected setup leaves the previous registry in use if one exists. Weekly maintenance, including automatic additions, demotions and removals, is not built yet (FR-SCH-05, FR-SRC-07).

**Feed addresses are not listed here on purpose.** Feed URLs change. In setup mode the Steward finds each source's current RSS/Atom feed, tests it, and records it. A source whose feed can't be found or read is recorded as failed, not guessed. Where an address was checked by hand, `seed_sources.yaml` carries it as an optional `feed_hint`; the Steward tries the hint first and falls back to discovery from the homepage (feed `<link>` tags, `/feed`, `/rss`). A hint is a starting point, never a guarantee: it is tested like any other candidate. `cbc` and `moneycontrol` have no hint: the hand-checked address for CBC could not be fetched and Moneycontrol's returned HTTP 403, so both rely on discovery.

**Owner groups** marked *confirm* need ownership review. Setup logs them and preserves the configured owner group. Same-owner outlets and different feeds from one outlet count as **one** independent source (FR-SRC-05). The new feed hints were supplied from checks on 2026-12-07.

**In `seed_sources.yaml`**, an owner group marked *confirm* has `confirm_owner: true`. Paywalled "partly" and "yes" both use `paywalled: true` (facts are confirmed only from visible text, FR-SRC-09), with the difference kept in `notes`. A source in §5 has `enabled: false` and a `disabled_reason`: it stays in the file and in the tables, but the Steward does not put it in the registry. A test checks that the file matches the tables below.

---

## 1. Evidence sources

Can verify stories and confirm facts; shown to readers as sources.

### 1.1 Wire services and major general outlets
| id | Name | Homepage | Sections | Owner group | Tier | Paywalled |
|---|---|---|---|---|---|---|
| `reuters` | Reuters | reuters.com | all five | thomson-reuters | 1 | no |
| `ap` | Associated Press | apnews.com | all five | associated-press | 1 | no |
| `afp` | AFP (English) | afp.com | world | afp | 1 | no |
| `bbc` | BBC News | bbc.com/news | world, tech, research | bbc | 1 | no |
| `guardian` | The Guardian | theguardian.com | world, tech, industry_policy | guardian-media-group | 1 | no |
| `npr` | NPR | npr.org | world, tech | npr | 1 | no |
| `dw` | Deutsche Welle | dw.com | world | dw | 1 | no |
| `thehindu` | The Hindu | thehindu.com | world, industry_policy | the-hindu-group | 1 | partly |
| `indianexpress` | The Indian Express | indianexpress.com | world, tech | indian-express-group | 1 | partly |
| `aljazeera` | Al Jazeera | aljazeera.com | world | al-jazeera-media-network | 2 | no |
| `france24` | France 24 | france24.com | world | france-medias-monde | 1 | no |
| `abcau` | ABC Australia | abc.net.au/news | world | abc-australia | 1 | no |
| `cbc` | CBC News | cbc.ca/news | world | cbc-radio-canada | 1 | no |
| `ndtv` | NDTV | ndtv.com | world | adani-group | 2 | no |
| `hindustantimes` | Hindustan Times | hindustantimes.com | world | ht-media | 2 | no |
| `scroll` | Scroll | scroll.in | world | scroll | 2 | no |

### 1.2 Established tech press
| id | Name | Homepage | Sections | Owner group | Tier | Paywalled |
|---|---|---|---|---|---|---|
| `arstechnica` | Ars Technica | arstechnica.com | tech, tools_agents, research | conde-nast | 2 | no |
| `wired` | Wired | wired.com | tech, tools_agents | conde-nast | 2 | partly |
| `theverge` | The Verge | theverge.com | tech, tools_agents | vox-media (*confirm*) | 2 | partly |
| `techcrunch` | TechCrunch | techcrunch.com | tech, tools_agents, industry_policy | yahoo (*confirm*) | 2 | no |
| `theregister` | The Register | theregister.com | tech, tools_agents | *confirm* | 2 | no |
| `venturebeat` | VentureBeat | venturebeat.com | tools_agents, tech | *confirm* | 2 | no |
| `infoq` | InfoQ | infoq.com | tools_agents | *confirm* | 2 | no |
| `thenewstack` | The New Stack | thenewstack.io | tools_agents | *confirm* | 2 | no |
| `ieeespectrum` | IEEE Spectrum | spectrum.ieee.org | tech, research | ieee | 2 | no |
| `mittr` | MIT Technology Review | technologyreview.com | tech, research, tools_agents | mit | 2 | partly |
| `zdnet` | ZDNet | zdnet.com | tech | ziff-davis | 2 | no |
| `404media` | 404 Media | 404media.co | tech | 404-media | 2 | partly |
| `restofworld` | Rest of World | restofworld.org | industry_policy | rest-of-world | 2 | no |
| `engadget` | Engadget | engadget.com | tech | yahoo | 2 | no |
| `bleepingcomputer` | BleepingComputer | bleepingcomputer.com | tech | bleeping-computer | 2 | no |
| `therecord` | The Record | therecord.media | tech, industry_policy | recorded-future | 2 | no |
| `cyberscoop` | CyberScoop | cyberscoop.com | tech, industry_policy | scoop-news-group | 2 | no |
| `securityweek` | SecurityWeek | securityweek.com | tech | securityweek | 2 | no |
| `siliconangle` | SiliconANGLE | siliconangle.com | tech, tools_agents, industry_policy | siliconangle | 2 | no |
| `geekwire` | GeekWire | geekwire.com | tech, industry_policy | geekwire | 2 | no |
| `tomshardware` | Tom's Hardware | tomshardware.com | tech | future-plc | 2 | no |

Engadget uses the existing `yahoo` key. TechCrunch shares that key pending ownership review, so the two cannot corroborate each other in the meantime.

### 1.3 Business, industry and policy
| id | Name | Homepage | Sections | Owner group | Tier | Paywalled |
|---|---|---|---|---|---|---|
| `cnbc` | CNBC | cnbc.com | industry_policy, tech | *confirm* | 1 | no |
| `axios` | Axios | axios.com | industry_policy, tech | *confirm* | 2 | no |
| `politico` | Politico (technology) | politico.com | industry_policy | *confirm* | 2 | partly |
| `mint` | Mint | livemint.com | industry_policy, tech | ht-media | 1 | partly |
| `bloomberg` | Bloomberg | bloomberg.com | industry_policy | bloomberg | 1 | **yes** (headline + excerpt only) |
| `ft` | Financial Times | ft.com | industry_policy | *confirm* | 1 | **yes** (headline + excerpt only) |
| `moneycontrol` | Moneycontrol | moneycontrol.com | industry_policy | network18-reliance | 2 | partly |
| `economictimes` | The Economic Times | economictimes.indiatimes.com | industry_policy | times-group | 1 | partly |

Reuters and AP business coverage comes through the same sources as §1.1 (same owner groups); they are not separate sources.

### 1.4 Science and research publications
| id | Name | Homepage | Sections | Owner group | Tier | Paywalled |
|---|---|---|---|---|---|---|
| `nature` | Nature (news) | nature.com | research | springer-nature | 2 | partly |
| `science` | Science (news) | science.org | research | aaas | 2 | partly |
| `newscientist` | New Scientist | newscientist.com | research | *confirm* | 2 | partly |
| `quanta` | Quanta Magazine | quantamagazine.org | research | simons-foundation | 2 | no |
| `sciam` | Scientific American | scientificamerican.com | research | springer-nature | 2 | partly |
| `livescience` | Live Science | livescience.com | research | future-plc | 2 | no |
| `space` | Space.com | space.com | research | future-plc | 2 | no |
| `statnews` | STAT | statnews.com | research | boston-globe-media | 2 | **yes** (headline + excerpt only) |

Nature and Scientific American share `springer-nature`. Tom's Hardware, Live Science and Space.com share `future-plc`. Each group counts once.

Other shared owner groups in the lists above: Ars Technica and Wired (conde-nast); Hindustan Times and Mint (ht-media). Each pair counts as one.

### 1.5 Section feeds of existing outlets

These feeds use the same reader-facing name, owner group, role, tier and paywall flag as the outlet's main entry.

| id | Name | Homepage | Sections | Owner group | Tier | Paywalled |
|---|---|---|---|---|---|---|
| `bbc-tech` | BBC News | bbc.com/news | tech | bbc | 1 | no |
| `bbc-science` | BBC News | bbc.com/news | research | bbc | 1 | no |
| `guardian-tech` | The Guardian | theguardian.com | tech, industry_policy | guardian-media-group | 1 | no |
| `guardian-science` | The Guardian | theguardian.com | research | guardian-media-group | 1 | no |
| `npr-tech` | NPR | npr.org | tech | npr | 1 | no |
| `npr-science` | NPR | npr.org | research | npr | 1 | no |
| `dw-science` | Deutsche Welle | dw.com | research | dw | 1 | no |
| `thehindu-tech` | The Hindu | thehindu.com | tech, industry_policy | the-hindu-group | 1 | partly |
| `thehindu-science` | The Hindu | thehindu.com | research | the-hindu-group | 1 | partly |
| `indianexpress-tech` | The Indian Express | indianexpress.com | tech | indian-express-group | 1 | partly |
| `hindustantimes-tech` | Hindustan Times | hindustantimes.com | tech | ht-media | 2 | no |
| `cnbc-tech` | CNBC | cnbc.com | tech, industry_policy | cnbc (*confirm*) | 1 | no |
| `mint-tech` | Mint | livemint.com | tech, industry_policy | ht-media | 1 | partly |
| `economictimes-tech` | The Economic Times | economictimes.indiatimes.com | tech, industry_policy | times-group | 1 | partly |
| `ft-tech` | Financial Times | ft.com | tech, industry_policy | ft (*confirm*) | 1 | **yes** (headline + excerpt only) |
| `france24-tech` | France 24 | france24.com | tech, industry_policy | france-medias-monde | 1 | no |

---

## 2. Discovery sources

Help notice stories. They count toward "found in 2+ places", but a story also needs at least one evidence outlet (FR-BAR-01). Discovery entries never appear as published sources or confirm facts (FR-SRC-02).

| id | Name | Where | Sections | Category | Owner group |
|---|---|---|---|---|---|
| `hn` | Hacker News | Official API: top stories + Show HN | tools_agents, tech, research | community | y-combinator |
| `r-opencode` | r/opencode | Public subreddit feed | tools_agents | community | reddit |
| `r-antigravity` | r/google_antigravity | Public subreddit feed | tools_agents | community | reddit |
| `r-localllama` | r/LocalLLaMA | Public subreddit feed | tools_agents, research | community | reddit |
| `r-machinelearning` | r/MachineLearning | Public subreddit feed | research | community | reddit |
| `gh-trending` | GitHub trending | Page read | tools_agents | community | microsoft |
| `arxiv-ai` | arXiv cs.AI | arXiv listing/API | research | preprint | arxiv |
| `arxiv-cl` | arXiv cs.CL | arXiv listing/API | research | preprint | arxiv |
| `arxiv-lg` | arXiv cs.LG | arXiv listing/API | research | preprint | arxiv |
| `openai-blog` | OpenAI news | openai.com/news | tools_agents, tech | company_blog | openai |
| `anthropic-blog` | Anthropic news | anthropic.com/news | tools_agents, tech | company_blog | anthropic |
| `google-blog` | Google blog (AI) | blog.google | tools_agents, tech | company_blog | google |
| `deepmind-blog` | Google DeepMind blog | deepmind.google | research, tools_agents | company_blog | google |
| `meta-ai-blog` | Meta AI blog | ai.meta.com/blog | research, tools_agents | company_blog | meta |
| `microsoft-blog` | Microsoft blogs | blogs.microsoft.com | tech, tools_agents | company_blog | microsoft |
| `aws-blog` | AWS / Amazon news | aws.amazon.com/blogs, aboutamazon.com | tech, tools_agents | company_blog | amazon |
| `nvidia-blog` | NVIDIA blog | blogs.nvidia.com | tech | company_blog | nvidia |
| `hf-blog` | Hugging Face blog | huggingface.co/blog | tools_agents, research | company_blog | hugging-face |
| `mistral-blog` | Mistral AI news | mistral.ai/news | tools_agents | company_blog | mistral-ai |
| `github-blog` | GitHub blog | github.blog | tools_agents | company_blog | microsoft |
| `github-changelog` | GitHub Changelog | github.blog/changelog | tools_agents | company_blog | microsoft |
| `google-research` | Google Research blog | research.google/blog | research, tools_agents | company_blog | google |
| `aws-news` | AWS News Blog | aws.amazon.com/blogs/aws | tech, tools_agents | company_blog | amazon |
| `apple-newsroom` | Apple Newsroom | apple.com/newsroom | tech | company_blog | apple |

Discovery sources run by the same owner count as one place (FR-SRC-05). This applies to the four subreddits, the three arXiv listings, the Google blogs, the Microsoft and GitHub feeds and listing, and the Amazon blogs.

Subreddits and GitHub trending may block requests from cloud servers. They are discovery only, so losing them never breaks an edition.

---

## 3. Inclusion rules

### 3.1 An evidence source must
- Be a real, identifiable publication with a known owner
- Publish reporting, not mainly opinion or analysis
- Not be a content farm, tabloid or state-directed outlet
- Publish in English
- Have a working feed or listing

### 3.2 State-directed media
Outlets whose editorial line is set by a government are excluded. **Public broadcasters with legally protected editorial independence** (such as BBC, NPR and DW) are allowed. The Steward records the reason for each.

**Editorial note (2026-12-04).** With no wire services available (§5), several world outlets are publicly funded: BBC, DW, NPR, CBC, ABC Australia, France 24 and Al Jazeera. They have different owner groups and different funders, so they are independent of each other and the bar is unaffected. Al Jazeera is funded by the state of Qatar; it is included at tier 2, with that noted in the registry.

### 3.3 Always excluded
Opinion and analysis sections of any outlet, clickbait, entertainment, tabloids, state-directed media, content farms, press-release aggregators, and forum or social threads other than the discovery list above. A2 also checks for shopping deals and product reviews in feed labels, URL paths and headlines.

---

## 4. Coverage check

Every section must have working evidence sources from **at least 3 different owner groups**. The Steward checks this when it vets a replacement registry (FR-STW-03). The table lists configured groups, so it can include feeds that were unreachable at setup.

| Section | Evidence owner groups in the starting list |
|---|---|
| World News | abc-australia, adani-group, al-jazeera-media-network, bbc, cbc-radio-canada, dw, france-medias-monde, guardian-media-group, ht-media, indian-express-group, npr, scroll, the-hindu-group |
| Tools & Agents | conde-nast, infoq, mit, siliconangle, the-new-stack, vox-media, yahoo |
| Research | aaas, bbc, boston-globe-media, conde-nast, dw, future-plc, guardian-media-group, ieee, mit, npr, simons-foundation, springer-nature, the-hindu-group |
| Tech News | 404-media, bbc, bleeping-computer, cnbc, conde-nast, france-medias-monde, ft, future-plc, geekwire, guardian-media-group, ht-media, ieee, indian-express-group, mit, npr, recorded-future, scoop-news-group, securityweek, siliconangle, the-hindu-group, times-group, vox-media, yahoo, ziff-davis |
| Industry & Policy | bloomberg, cnbc, france-medias-monde, ft, geekwire, guardian-media-group, ht-media, network18-reliance, politico, recorded-future, rest-of-world, scoop-news-group, siliconangle, the-hindu-group, times-group, yahoo |

Disabled sources (§5) are left out of this table.

---

## 5. Disabled in the starting list

Kept in `seed_sources.yaml` with `enabled: false` and the reason below, not deleted, so the decision stays on record. The Steward does not put them in the registry.

| id | Reason |
|---|---|
| `reuters` | No public feed; requests are blocked. |
| `ap` | No public feed; requests are blocked. |
| `afp` | No public feed; requests are blocked. |
| `axios` | Blocks automated requests (HTTP 403 on the homepage). |
| `venturebeat` | Rate-limits even a first request. |
| `theregister` | robots.txt disallows the feed path |
| `newscientist` | robots.txt disallows the feed path |

---

## 6. Considered and rejected

Looked at on 2026-12-04 and not added as new sources.

| Outlet | Reason |
|---|---|
| The Register | robots.txt disallows the feed path. Disabled in §5; the entry is kept. |
| New Scientist | robots.txt disallows the feed path. Disabled in §5; the entry is kept. |
| Euractiv | Considered and rejected. |
| Lawfare | Considered and rejected. |
| The Print | Considered and rejected. |
