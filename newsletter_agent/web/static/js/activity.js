import { el, formatDuration } from "./dom.js";
import { icon } from "./icons.js";

const TOOL_ICONS = {
  search_hacker_news: "search", search_news_feeds: "search", search_web: "search",
  read_article: "file-text", summarize_article: "pencil-line", render_newsletter: "file-text",
  send_newsletter: "send",
};

/** A log of everything the agent did, grouped by stage. */
export function createActivity() {
  const list = el("ol", { className: "activity" });
  let stageStarted = null;

  function closeStage(time) {
    const duration = list.lastElementChild?.querySelector(".duration");
    if (duration && stageStarted) duration.textContent = formatDuration(new Date(time) - stageStarted);
  }

  function row(name, text, className = "") {
    if (!list.children.length) return;
    list.lastElementChild.querySelector("ul").append(el("li", { className }, icon(name), el("span", { textContent: text })));
  }

  function add(event) {
    if (["stage", "approval", "done", "error"].includes(event.type)) {
      closeStage(event.time);
      stageStarted = new Date(event.time);
      list.append(el("li", { className: event.type },
        el("div", { className: "activity-head" }, el("b", { textContent: event.message }),
          el("span", { className: "duration" }),
          el("time", { textContent: stageStarted.toLocaleTimeString("en-GB") })),
        el("ul")));
      return;
    }
    row(TOOL_ICONS[event.data.tool] ?? (event.data.passed === false ? "circle-alert" : "check"), event.message);
    event.data.issues?.forEach((issue) => row("pencil-line", issue, "fix"));
  }

  return { element: list, add };
}
