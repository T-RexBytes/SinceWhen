// Story page (Theme.md §9).
import { copy, sectionNames, sectionOrder, storyCopy } from "../content";
import { routeHash } from "../router";
import type { Edition, Fact, FactLabel, SourceRef, Story } from "../types";
import { element, fragmentLink, sourceLink, storyTime } from "./dom";
import { outletNames, storyParagraphs } from "./story-text";

const factLabels = {
  confirmed: copy.confirmed,
  claim: copy.claim,
  figures_differ: copy.figuresDiffer,
} satisfies Record<FactLabel, string>;

const numberFormat = new Intl.NumberFormat("en-IN", { maximumSignificantDigits: 21 });
const copiedDurationMs = 2000;

export function findEditionStory(
  edition: Edition,
  id: string,
): { story: Story; next: Story | undefined } | undefined {
  const stories = [
    ...edition.trending,
    ...sectionOrder.flatMap((section) => edition.sections[section]),
    ...edition.forming,
  ];
  const index = stories.findIndex((story) => story.id === id);
  const story = stories[index];
  if (story === undefined) return;
  const later = stories
    .slice(index + 1)
    .filter((candidate) => candidate.id !== id && candidate.bar === story.bar);
  const next = later.find((candidate) => candidate.section === story.section) ?? later[0];
  return { story, next };
}

function subsection(heading: string, body: HTMLElement, headingId = ""): HTMLElement {
  const section = element("section", "story-section");
  const title = element("h2", "t-section-title", heading);
  if (headingId !== "") title.id = headingId;
  section.append(title, body);
  return section;
}

function verificationLabel(label: FactLabel): HTMLElement {
  return element("span", `t-label story-${label.replaceAll("_", "-")}`, factLabels[label]);
}

function storyMeta(story: Story): HTMLElement {
  const row = element("div", "story-meta");
  const meta = element("p", "t-meta");
  const outlets = outletNames(story);
  if (outlets !== "")
    meta.append(element("span", "story-outlets", copy.from + outlets), copy.separator);
  meta.append(
    storyCopy.firstSeen,
    storyTime(story.first_seen),
    copy.separator,
    storyCopy.updated,
    storyTime(story.updated),
    copy.separator,
    storyCopy.independentSources(story.independent_count),
  );
  const button = element("button", "t-ui", storyCopy.copy);
  button.type = "button";
  const status = element("span", "visually-hidden");
  status.setAttribute("role", "status");
  row.append(meta, button, status);

  let pending = false;
  let reset: ReturnType<typeof setTimeout> | undefined;
  async function copyAddress(): Promise<void> {
    if (pending) return;
    pending = true;
    clearTimeout(reset);
    status.textContent = "";
    button.textContent = storyCopy.copy;
    try {
      await navigator.clipboard.writeText(window.location.href);
      button.textContent = storyCopy.copied;
      status.className = "visually-hidden";
      status.textContent = storyCopy.copied;
      reset = setTimeout(() => {
        button.textContent = storyCopy.copy;
        status.textContent = "";
      }, copiedDurationMs);
    } catch {
      status.className = "story-copy-status t-meta";
      status.textContent = storyCopy.copyFailed;
    } finally {
      pending = false;
    }
  }
  button.addEventListener("click", () => {
    void copyAddress();
  });
  return row;
}

function factOutlets(ids: string[], sources: Map<string, SourceRef>): string {
  const outlets = ids.flatMap((id) => {
    const source = sources.get(id);
    return source === undefined ? [] : [source.outlet];
  });
  return [...new Set(outlets)].join(", ");
}

function numberRows(facts: Fact[], sources: Map<string, SourceRef>): HTMLTableSectionElement[] {
  const groups: HTMLTableSectionElement[] = [];
  for (const fact of facts) {
    const values =
      fact.label === "figures_differ"
        ? fact.values.map(({ value, unit, source_item_id }) => ({
            value,
            unit,
            ids: [source_item_id],
          }))
        : fact.value === null
          ? []
          : [{ value: fact.value, unit: fact.unit, ids: fact.source_item_ids }];
    if (values.length === 0) continue;

    const group = element("tbody");
    group.setAttribute("role", "rowgroup");
    values.forEach(({ value, unit, ids }, index) => {
      const row = element("tr");
      row.setAttribute("role", "row");
      const amount = element("td", "story-number-value", numberFormat.format(value));
      amount.setAttribute("role", "cell");
      if (unit !== null)
        amount.append(element("span", "story-unit", unit === "%" ? unit : ` ${unit}`));
      const source = element("td", "story-number-source", factOutlets(ids, sources));
      source.setAttribute("role", "cell");
      if (index === 0) {
        const name = element("th", "story-number-what", fact.text);
        name.setAttribute("role", "rowheader");
        name.scope = values.length > 1 ? "rowgroup" : "row";
        name.rowSpan = values.length;
        const label = element("td", "story-number-label");
        label.setAttribute("role", "cell");
        label.rowSpan = values.length;
        label.append(verificationLabel(fact.label));
        row.append(name, amount, label, source);
      } else {
        row.append(amount, source);
      }
      group.append(row);
    });
    groups.push(group);
  }
  return groups;
}

function renderNumbers(facts: Fact[], sources: Map<string, SourceRef>): HTMLElement | null {
  const groups = numberRows(facts, sources);
  if (groups.length === 0) return null;

  const headingId = "story-numbers-title";
  const table = element("table", "story-numbers t-table");
  table.setAttribute("aria-labelledby", headingId);
  // Preserve the table's accessibility tree when the phone layout stacks cells.
  table.setAttribute("role", "table");
  const head = element("thead");
  const columns = element("tr");
  for (const title of storyCopy.numberColumns) {
    const column = element("th", "", title);
    column.scope = "col";
    columns.append(column);
  }
  head.append(columns);
  table.append(head, ...groups);
  return subsection(storyCopy.numbers, table, headingId);
}

function factList(facts: Fact[], sources: Map<string, SourceRef>): HTMLUListElement {
  const list = element("ul", "story-facts t-body");
  for (const fact of facts) {
    const item = element("li");
    const row = element("div", "story-fact");
    const text = element("span", "", fact.text);
    if (fact.claimed_by !== null) text.append(" ", storyCopy.claimedBy(fact.claimed_by));
    text.append(" ", verificationLabel(fact.label));
    const outlets = factOutlets(fact.source_item_ids, sources);
    row.append(text);
    if (outlets !== "") row.append(element("span", "t-meta", outlets));
    item.append(row);
    list.append(item);
  }
  return list;
}

function renderFacts(story: Story, sources: Map<string, SourceRef>): HTMLElement[] {
  const brief = story.brief;
  const sections: HTMLElement[] = [];
  const facts = new Map(story.facts.map((fact) => [fact.id, fact]));
  const resolve = (ids: string[]): Fact[] =>
    ids.flatMap((id) => {
      const fact = facts.get(id);
      return fact === undefined ? [] : [fact];
    });
  const numbers = renderNumbers(brief == null ? story.facts : resolve(brief.numbers), sources);
  if (numbers !== null) sections.push(numbers);
  const confirmed =
    brief == null
      ? story.facts.filter((fact) => fact.label === "confirmed")
      : resolve(brief.confirmed);
  if (confirmed.length > 0) sections.push(subsection(copy.confirmed, factList(confirmed, sources)));
  const claimed =
    brief == null ? story.facts.filter((fact) => fact.label === "claim") : resolve(brief.claimed);
  if (claimed.length > 0) sections.push(subsection(storyCopy.claimed, factList(claimed, sources)));
  return sections;
}

function renderTimeline(timeline: Story["timeline"]): HTMLElement {
  const list = element("ol", "story-timeline");
  list.setAttribute("role", "list");
  for (const entry of [...timeline].sort((a, b) => Date.parse(b.at) - Date.parse(a.at))) {
    const item = element("li");
    item.append(storyTime(entry.at, "t-meta"), element("span", "t-body", entry.text));
    list.append(item);
  }
  return subsection(storyCopy.timeline, list);
}

function renderSources(sources: SourceRef[]): HTMLElement {
  const list = element("ul", "story-sources");
  list.setAttribute("role", "list");
  for (const source of sources) {
    const item = element("li");
    const citation = element("p", "report-headline");
    citation.append(sourceLink(source.url, source.title));
    const details = element("p", "t-meta");
    details.append(storyTime(source.published_at));
    const reason = source.why.trim();
    if (reason !== "" && reason !== storyCopy.reportFrom(source.outlet))
      details.append(copy.separator, source.why);
    item.append(element("p", "story-outlet t-meta", source.outlet), citation, details);
    list.append(item);
  }
  return subsection(storyCopy.sources, list);
}

export function renderStory(story: Story, next?: Story): HTMLElement {
  const article = element("article", "story-page reading-column");
  const section = sectionNames[story.section];
  const header = element("header", "story-header");
  const labels = element("p", "t-label", section.name);
  if (story.status === "update")
    labels.append(copy.separator, element("span", "update", copy.update));
  header.append(labels, element("h1", "t-story-page", story.headline), storyMeta(story));
  article.append(header, element("hr", "rule"));

  const sources = new Map(story.sources.map((source) => [source.item_id, source]));
  const text = element("div", "story-text t-body");
  const [opening, ...rest] = storyParagraphs(story, true);
  if (opening === undefined) text.append(element("p", "", storyCopy.noSummary));
  else
    text.append(
      element("p", "opening", opening),
      ...rest.map((sentence) => element("p", "", sentence)),
    );
  article.append(text, ...renderFacts(story, sources));
  if (story.status === "update" && story.timeline.length > 0)
    article.append(renderTimeline(story.timeline));
  if (story.sources.length > 0) article.append(renderSources(story.sources));

  const ending = element("div", "story-ending");
  const nav = element("nav", "story-nav t-ui");
  nav.append(fragmentLink(routeHash({ name: "front" }), "story-back", storyCopy.back));
  if (next !== undefined) {
    nav.append(
      fragmentLink(
        routeHash({ name: "story", id: next.id }),
        "",
        storyCopy.next(sectionNames[next.section].name, next.headline),
      ),
    );
  }
  ending.append(
    element("hr", "rule"),
    element("p", "t-meta", storyCopy.disclosure[story.written_by]),
    nav,
  );
  article.append(ending);
  return article;
}
