import { createActivity } from "./activity.js";
import { api } from "./api.js";
import { approvalPanel } from "./approval.js";
import {
  average, capitalize, createdAt, el, emptyState, formatDate, formatDay, formatDuration, linkButton,
  MODES, statusLabel,
} from "./dom.js";
import { icon } from "./icons.js";
import { progressSteps } from "./progress.js";

const TABS = ["Email", "Stories", "Review", "Activity"];

/** One issue: live while the agent works on it, then a record of what was sent. */
export async function issueView(page, { config, params: [id] }) {
  let run = null;
  try {
    run = await api(`/runs/${id}`);
  } catch (error) {
    if (error.status !== 404) throw error;
  }
  const record = run ? null : await api(`/issues/${id}`);
  const view = createLayout(page, id, config);

  if (record) {
    record.activity.forEach(view.log);
    await view.showRecord(record);
    return null;
  }

  view.setHeader(run.goal, "running", run);
  view.setDetails({ mode: run.mode, model: config.demo ? "Demo" : config.model });
  view.selectTab("Activity");
  const stream = new EventSource(`/api/runs/${id}/events`);
  stream.onopen = () => view.setConnection(true);
  stream.onerror = () => view.setConnection(false);
  stream.onmessage = async ({ data }) => {
    const event = JSON.parse(data);
    view.log(event);
    if (event.type === "approval") view.askApproval(event.data);
    else view.clearApproval();

    if (event.type === "approval") view.setHeader(run.goal, "waiting", run);
    else if (event.type === "error") {
      stream.close();
      view.setHeader(run.goal, "failed", run);
      view.showError(event.message);
    } else if (event.type === "done") {
      stream.close();
      if (event.data.status === "cancelled") view.setHeader(run.goal, "cancelled", run);
      else await view.showRecord(await api(`/issues/${id}`));
    } else view.setHeader(run.goal, "running", run);
  };
  return () => stream.close();
}

function createLayout(page, id, config) {
  const events = [];
  const stories = new Map();
  const reviews = [];
  const activity = createActivity();
  let shownStatus = "";

  const header = el("div", { className: "issue-header" });
  const steps = el("div", { className: "panel" });
  const notices = el("div", { className: "notices" });
  const details = el("dl", { className: "details" });
  const scores = el("section", { className: "panel padded", hidden: true });
  const tabList = el("div", { className: "tabs", attrs: { role: "tablist", "aria-label": "Issue" } });
  const work = el("section", { className: "panel" }, tabList);

  const tabs = Object.fromEntries(TABS.map((name) => {
    const count = el("span", { className: "count" });
    const tab = el("button", {
      type: "button", id: `tab-${name}`, onclick: () => selectTab(name),
      attrs: { role: "tab", "aria-controls": `panel-${name}` },
    }, name, count);
    const panel = el("div", { id: `panel-${name}`, attrs: { role: "tabpanel", "aria-labelledby": `tab-${name}` } });
    tabList.append(tab);
    work.append(panel);
    return [name, { tab, panel, count }];
  }));
  tabList.onkeydown = ({ key }) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[key];
    if (!step) return;
    const now = TABS.findIndex((name) => tabs[name].tab.ariaSelected === "true");
    const next = TABS[(now + step + TABS.length) % TABS.length];
    selectTab(next);
    tabs[next].tab.focus();
  };
  tabs.Activity.panel.append(activity.element);
  tabs.Email.panel.append(emptyState("Not written yet", "The email appears here as soon as the first draft passes review."));
  tabs.Stories.panel.append(emptyState("No stories yet", "The agent is still looking."));
  tabs.Review.panel.append(emptyState("Not reviewed yet", "Scores appear after the first draft."));

  page.append(
    el("nav", { className: "crumbs", attrs: { "aria-label": "Breadcrumb" } }, el("a", { href: "#/", textContent: "Issues" }), icon("chevron-right"),
      el("span", { textContent: formatDate(createdAt(id)) })),
    header, steps, notices,
    el("div", { className: "with-aside" }, work,
      el("aside", {}, el("section", { className: "panel padded" }, el("h2", { textContent: "Details" }), details), scores)));

  function selectTab(name) {
    for (const [key, { tab, panel }] of Object.entries(tabs)) {
      tab.setAttribute("aria-selected", key === name);
      tab.tabIndex = key === name ? 0 : -1;
      panel.hidden = key !== name;
    }
    fitPreview(tabs.Email.panel.querySelector("iframe"));
  }

  function setHeader(title, status, { goal, mode }, downloads) {
    if (shownStatus === status + title) return;
    shownStatus = status + title;
    document.title = `${title} | Newsletter Agent`;
    const finished = !["running", "waiting"].includes(status);
    const again = new URLSearchParams({ goal, mode });
    header.replaceChildren(
      el("div", {}, el("h1", { textContent: title }), el("p", { attrs: { role: "status" } }, statusLabel(status))),
      el("div", { className: "actions" }, finished && linkButton("Run again", `#/new?${again}`, { iconName: "rotate-cw" }), downloads));
  }

  function setDetails({ mode, model, considered, recipients }) {
    const first = events[0] && new Date(events[0].time);
    const last = events.length && new Date(events.at(-1).time);
    const rows = [
      ["Mode", MODES[mode]], ["Model", model],
      ["Articles found", considered], ["Recipients", recipients],
      ["Duration", recipients !== undefined && first ? formatDuration(last - first) : undefined],
    ];
    details.replaceChildren(...rows.filter(([, value]) => value !== undefined)
      .flatMap(([name, value]) => [el("dt", { textContent: name }), el("dd", { textContent: value })]));
  }

  function log(event) {
    events.push(event);
    activity.add(event);
    steps.replaceChildren(progressSteps(events));
    if (event.type === "stage" && event.stage === "select") stories.clear();
    if (event.data.title) {
      stories.set(event.data.title, event.data);
      showStories([...stories.values()]);
    }
    if (event.type === "review") {
      reviews.push({ round: reviews.length + 1, passed: event.data.passed, scores: event.data.scores, issues: event.data.issues });
      showReviews(reviews);
    }
  }

  function showStories(items) {
    tabs.Stories.count.textContent = items.length;
    tabs.Stories.panel.replaceChildren(el("ol", { className: "stories" }, ...items.map((story) => el("li", {},
      story.url ? el("a", { href: story.url, target: "_blank", rel: "noopener" }, story.title, icon("external-link")) : el("b", { textContent: story.title }),
      el("p", { className: "muted small", textContent: [story.source, formatDay(story.published_at)].filter(Boolean).join(", ") }),
      story.reason && el("p", { textContent: story.reason })))));
  }

  function showReviews(rounds) {
    tabs.Review.count.textContent = rounds.length;
    const latest = rounds.at(-1);
    tabs.Review.panel.replaceChildren(...rounds.toReversed().map((review) => el("article", { className: "review" },
      el("div", { className: "review-head" }, el("h3", { textContent: `Draft ${review.round}` }),
        el("span", { className: review.passed ? "status sent" : "status waiting" },
          icon(review.passed ? "circle-check" : "circle-alert"), review.passed ? "Passed" : "Sent back")),
      el("p", { className: "muted", textContent: Object.entries(review.scores).map(([name, score]) => `${capitalize(name)} ${score}`).join(", ") }),
      review.issues.length > 0
        ? el("ul", {}, ...review.issues.map((issue) => el("li", { textContent: issue })))
        : el("p", { textContent: "No problems found." }))));

    scores.hidden = false;
    scores.replaceChildren(
      el("div", { className: "score-head" }, el("h2", { textContent: "Review score" }), el("strong", { textContent: average(latest.scores).toFixed(1) })),
      ...Object.entries(latest.scores).map(([name, score]) => el("div", { className: score < config.passing_score ? "score low" : "score" },
        el("span", { textContent: capitalize(name) }), el("span", { textContent: score }),
        el("i", {}, el("i", { style: `width:${score * 10}%` })))));
  }

  function showEmail(html, { subject, preheader }) {
    const frame = el("iframe", {
      title: "Email preview",
      attrs: { sandbox: "allow-same-origin allow-popups allow-popups-to-escape-sandbox" },
    });
    frame.onload = () => fitPreview(frame);
    // Links open in a new tab. Scripts stay blocked by the sandbox.
    frame.srcdoc = html.replace("<head>", '<head><base target="_blank">');
    const stage = el("div", { className: "preview" }, frame);
    const device = (label, name, mobile) => el("button", {
      type: "button", attrs: { "aria-pressed": !mobile },
      onclick: ({ currentTarget }) => {
        currentTarget.parentElement.querySelectorAll("button").forEach((other) => other.setAttribute("aria-pressed", other === currentTarget));
        stage.classList.toggle("mobile", mobile);
        fitPreview(frame);
      },
    }, icon(name), label);
    const rows = [["From", config.sender], ["Subject", subject], ["Preview text", preheader]];
    tabs.Email.panel.replaceChildren(
      el("div", { className: "email-head" },
        el("dl", {}, ...rows.flatMap(([name, value]) => [el("dt", { textContent: name }), el("dd", { textContent: value })])),
        el("div", { className: "toggle", attrs: { role: "group", "aria-label": "Preview size" } }, device("Desktop", "monitor", false), device("Mobile", "smartphone", true))),
      stage);
  }

  async function showRecord(record) {
    const html = await (await fetch(`/api/issues/${id}/html`)).text();
    const files = [["html", "HTML"], ["markdown", "Markdown"], ...(record.delivery ? [["email", "Email (.eml)"]] : [])];
    const menu = el("details", { className: "menu" },
      el("summary", { className: "button" }, icon("download"), "Download", icon("chevron-down")),
      el("div", {}, ...files.map(([kind, label]) => el("a", { href: `/api/issues/${id}/${kind}?download=true`, download: "", textContent: label }))));
    setHeader(record.subject, record.status, record, menu);
    setDetails({
      mode: record.mode, model: record.model === "demo" ? "Demo" : record.model.split("/").pop(),
      considered: record.articles_considered, recipients: record.delivery?.recipients ?? 0,
    });
    showStories(record.sources.map((source) => ({ ...source, reason: stories.get(source.title)?.reason })));
    showReviews(record.reviews.map(({ round, passed, critique: { issues, ...rest }, failed_checks: failed }) =>
      ({ round, passed, scores: rest, issues: [...failed.map((check) => check.message), ...issues] })));
    if (!events.length) steps.hidden = true; // Made before activity was recorded.
    if (record.status === "held") {
      showError("This issue was not sent because the final draft still breaks a rule. The Review tab lists what is wrong.");
    }
    showEmail(html, record);
    selectTab("Email");
  }

  function showError(message) {
    notices.append(el("div", { className: "banner bad", attrs: { role: "alert" } }, icon("circle-alert"), el("p", { textContent: message })));
  }

  function setConnection(connected) {
    notices.querySelector(".offline")?.remove();
    if (!connected) {
      notices.append(el("div", { className: "banner offline" }, icon("loader-circle"), el("p", { textContent: "Connection lost. Trying again." })));
    }
  }

  function clearApproval() {
    page.querySelector(".approval")?.remove();
  }

  function askApproval(request) {
    clearApproval();
    notices.after(approvalPanel(id, request, config));
    if (request.kind === "draft") {
      showEmail(request.html, request);
      selectTab("Email");
    }
  }

  return {
    askApproval, clearApproval, log, selectTab, setConnection, setDetails, setHeader, showError, showRecord,
  };
}

/** Make the preview as tall as the email, so the page scrolls instead of the frame. */
function fitPreview(frame) {
  const root = frame?.contentDocument?.documentElement;
  if (!root || !frame.offsetParent) return;
  frame.style.height = "0";
  frame.style.height = `${root.scrollHeight}px`;
}
