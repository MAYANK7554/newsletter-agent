import { average, el, plural } from "./dom.js";
import { icon } from "./icons.js";

const STEPS = [
  ["plan", "Plan"], ["research", "Research"], ["select", "Select"],
  ["write", "Write"], ["review", "Review"], ["send", "Send"],
];

/** Work out where a run stands from its events alone, so live and finished runs look the same. */
function summarize(events) {
  const notes = {};
  let current = -1;
  let drafts = 0;
  let picks = 0;
  let state = "active";
  for (const { type, stage, data } of events) {
    const index = STEPS.findIndex(([key]) => key === stage);
    if (index >= 0) { current = index; state = "active"; }
    if (type === "stage" && stage === "write") notes.write = `Draft ${++drafts}`;
    if (type === "stage" && stage === "select") { picks = 0; notes.research = plural(data.articles, "article"); }
    if (type === "review") notes.review = `${average(data.scores).toFixed(1)} out of 10`;
    if (type === "approval") state = "waiting";
    if (type === "error" || (type === "done" && data.status !== "sent")) state = "stopped";
    if (type === "done" && data.status === "sent") current = STEPS.length;
    if (data.newsletter_name) notes.plan = data.newsletter_name;
    if (data.title) notes.select = plural(++picks, "story", "stories");
    if (data.recipients) notes.send = plural(data.recipients, "recipient");
  }
  return { notes, current, state };
}

export function progressSteps(events) {
  const { notes, current, state } = summarize(events);
  return el("ol", { className: "steps", attrs: { "aria-label": "Progress" } }, ...STEPS.map(([key, label], index) => {
    const status = index < current ? "complete" : index === current ? state : "upcoming";
    const symbol = { complete: "check", active: "loader-circle", waiting: "clock", stopped: "circle-x" }[status];
    return el("li", { className: status, attrs: index === current ? { "aria-current": "step" } : {} },
      el("span", { className: "step-mark" }, symbol ? icon(symbol) : String(index + 1)),
      el("span", { className: "step-text" }, el("b", { textContent: label }),
        el("span", { textContent: (index <= current && notes[key]) || "" })));
  }));
}
