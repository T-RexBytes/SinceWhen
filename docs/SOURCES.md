# Since When — Starting Sources

The starting list the Source Steward turns into the first registry (setup mode, T-M1-06). It becomes `config/seed_sources.yaml`. After setup, the **Steward maintains the registry automatically** (PRD FR-SRC-07); this file is not edited to manage sources day to day.

**Feed addresses are not listed here on purpose.** Feed URLs change. In setup mode the Steward finds each source's current RSS/Atom feed from its homepage (feed `<link>` tags, `/feed`, `/rss`), tests it, and records it. A source whose feed can't be found or read is recorded as failed, not guessed.

**Owner groups** marked *confirm* are checked by the Steward at setup (publisher "About" pages). Getting them right matters: same-owner outlets count as **one** independent source (FR-SRC-05).

**In `seed_sources.yaml`**, an owner group marked *confirm* has `confirm_owner: true` (it is written as the outlet's own name until confirmed), and Paywalled "partly" and "yes" are both `paywalled: true` (facts are confirmed only from visible text, FR-SRC-09), with the difference kept in `notes`. A test checks that the file matches the tables below.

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

### 1.2 Established tech press
| id | Name | Homepage | Sections | Owner group | Tier | Paywalled |
|---|---|---|---|---|---|---|
| `arstechnica` | Ars Technica | arstechnica.com | tech, tools_agents, research | conde-nast | 2 | no |
| `wired` | Wired | wired.com | tech, tools_agents | conde-nast | 2 | partly |
| `theverge` | The Verge | theverge.com | tech, tools_agents | vox-media (*confirm*) | 2 | partly |
| `techcrunch` | TechCrunch | techcrunch.com | tech, tools_agents, industry_policy | *confirm* | 2 | no |
| `theregister` | The Register | theregister.com | tech, tools_agents | *confirm* | 2 | no |
| `venturebeat` | VentureBeat | venturebeat.com | tools_agents, tech | *confirm* | 2 | no |
| `infoq` | InfoQ | infoq.com | tools_agents | *confirm* | 2 | no |
| `thenewstack` | The New Stack | thenewstack.io | tools_agents | *confirm* | 2 | no |
| `ieeespectrum` | IEEE Spectrum | spectrum.ieee.org | tech, research | ieee | 2 | no |
| `mittr` | MIT Technology Review | technologyreview.com | tech, research, tools_agents | mit | 2 | partly |

### 1.3 Business, industry and policy
| id | Name | Homepage | Sections | Owner group | Tier | Paywalled |
|---|---|---|---|---|---|---|
| `cnbc` | CNBC | cnbc.com | industry_policy, tech | *confirm* | 1 | no |
| `axios` | Axios | axios.com | industry_policy, tech | *confirm* | 2 | no |
| `politico` | Politico (technology) | politico.com | industry_policy | *confirm* | 2 | partly |
| `mint` | Mint | livemint.com | industry_policy, tech | *confirm* | 1 | partly |
| `bloomberg` | Bloomberg | bloomberg.com | industry_policy | bloomberg | 1 | **yes** (headline + excerpt only) |
| `ft` | Financial Times | ft.com | industry_policy | *confirm* | 1 | **yes** (headline + excerpt only) |

Reuters and AP business coverage comes through the same sources as §1.1 (same owner groups); they are not separate sources.

### 1.4 Science and research publications
| id | Name | Homepage | Sections | Owner group | Tier | Paywalled |
|---|---|---|---|---|---|---|
| `nature` | Nature (news) | nature.com | research | springer-nature | 2 | partly |
| `science` | Science (news) | science.org | research | aaas | 2 | partly |
| `newscientist` | New Scientist | newscientist.com | research | *confirm* | 2 | partly |
| `quanta` | Quanta Magazine | quantamagazine.org | research | simons-foundation | 2 | no |
| `sciam` | Scientific American | scientificamerican.com | research | springer-nature | 2 | partly |

Nature and Scientific American share an owner group, so together they count as one independent source.

---

## 2. Discovery sources

Help notice stories and count toward "found in 2+ places". **Never** evidence, **never** shown to readers, **never** confirm facts (FR-SRC-02).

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

Owner groups merge discovery sources run by one company (same owner = one place, FR-SRC-05): the four subreddits are one place (Reddit), the three arXiv listings one (arXiv), Google and Google DeepMind one (Google), and GitHub trending, the GitHub blog and Microsoft's blogs one (Microsoft, GitHub's owner).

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

### 3.3 Always excluded
Opinion and analysis sections of any outlet, clickbait, entertainment, tabloids, state-directed media, content farms, press-release aggregators, and forum or social threads other than the discovery list above.

---

## 4. Coverage check

Every section must have evidence sources from **at least 3 different owner groups**; the Steward rejects any registry that breaks this (FR-STW-03).

| Section | Evidence owner groups in the starting list |
|---|---|
| World News | thomson-reuters, associated-press, afp, bbc, guardian, npr, dw, the-hindu-group, indian-express-group |
| Tools & Agents | thomson-reuters, associated-press, conde-nast, vox-media, techcrunch, the-register, venturebeat, infoq, the-new-stack, mit |
| Research | thomson-reuters, associated-press, bbc, conde-nast, ieee, mit, springer-nature, aaas, new-scientist, simons-foundation |
| Tech News | thomson-reuters, associated-press, bbc, guardian, npr, indian-express-group, conde-nast, vox-media, techcrunch, the-register, venturebeat, ieee, mit, cnbc, axios, mint |
| Industry & Policy | thomson-reuters, associated-press, guardian, the-hindu-group, techcrunch, cnbc, axios, politico, mint, bloomberg, ft |

(Owner groups marked *confirm* above are shown under their outlet names until the Steward confirms them.)
