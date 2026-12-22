import { api } from "./api.js";
import { createdAt, el, emptyState, formatDate, linkButton, MODES, pageHeader, statusLabel } from "./dom.js";
import { icon } from "./icons.js";

const FILTERS = [
  ["All", () => true],
  ["Needs approval", ({ status }) => status === "waiting"],
  ["In progress", ({ status }) => status === "running"],
  ["Sent", ({ status }) => status === "sent"],
  ["Not sent", ({ status }) => ["held", "cancelled", "failed"].includes(status)],
];
const REFRESH_MS = 3000;

/** The list of issues, with filters and search. */
export async function issuesView(page) {
  let issues = await api("/issues");
  let filter = "All";
  const newIssue = () => linkButton("New issue", "#/new", { iconName: "plus", variant: "primary" });

  page.append(pageHeader("Issues", { actions: [newIssue()] }));
  if (!issues.length) {
    page.append(el("div", { className: "panel" },
      emptyState("No issues yet", "Describe a newsletter and the agent will research, write and send it.", newIssue())));
    return null;
  }

  const search = el("input", { type: "search", placeholder: "Search by subject", attrs: { "aria-label": "Search issues by subject" } });
  const tabs = el("div", { className: "filters", attrs: { role: "group", "aria-label": "Filter by status" } });
  const body = el("tbody");
  const none = el("p", { className: "no-match muted", textContent: "No issues match.", hidden: true });

  function draw() {
    tabs.replaceChildren(...FILTERS.map(([name, test]) => el("button", {
      type: "button", attrs: { "aria-pressed": name === filter },
      onclick: () => { filter = name; draw(); },
    }, name, el("span", { textContent: issues.filter(test).length }))));

    const [, test] = FILTERS.find(([name]) => name === filter);
    const term = search.value.trim().toLowerCase();
    const shown = issues.filter((issue) => test(issue) && issue.title.toLowerCase().includes(term));
    none.hidden = shown.length > 0;
    body.replaceChildren(...shown.map((issue) => el("tr", {},
      el("td", { className: "main-cell" }, el("a", { href: `#/issues/${issue.id}`, textContent: issue.title })),
      el("td", {}, statusLabel(issue.status)),
      el("td", { className: "optional", textContent: MODES[issue.mode] }),
      el("td", { className: "number optional", textContent: issue.stories ?? "–" }),
      el("td", { className: "number optional", textContent: issue.score?.toFixed(1) ?? "–" }),
      el("td", { className: "date", textContent: formatDate(createdAt(issue.id)) }))));
  }

  search.oninput = draw;
  draw();
  page.append(el("div", { className: "panel" },
    el("div", { className: "table-tools" }, tabs, el("label", { className: "search" }, icon("search"), search)),
    el("table", { className: "data clickable" },
      el("thead", {}, el("tr", {},
        el("th", { textContent: "Subject" }), el("th", { textContent: "Status" }),
        el("th", { className: "optional", textContent: "Mode" }),
        el("th", { className: "number optional", textContent: "Stories" }),
        el("th", { className: "number optional", textContent: "Score" }),
        el("th", { textContent: "Created" }))),
      body),
    none));

  // Keep statuses current while something is running.
  const timer = setInterval(async () => {
    if (!issues.some(({ status }) => status === "running")) return;
    try {
      const latest = await api("/issues");
      if (JSON.stringify(latest) !== JSON.stringify(issues)) { issues = latest; draw(); }
    } catch { /* The next tick tries again. */ }
  }, REFRESH_MS);
  return () => clearInterval(timer);
}
