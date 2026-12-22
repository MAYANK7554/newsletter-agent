import { api } from "./api.js";
import { button, el, pageHeader, plural } from "./dom.js";
import { icon } from "./icons.js";

const EXAMPLES = [
  ["AI agent security", "Create a weekly newsletter on AI agent security for developers."],
  ["Open source tools", "Create a monthly newsletter on open source AI agent tools."],
  ["Startup funding", "Create a daily newsletter on AI startup funding for investors."],
];

function modeOption(value, title, text, checked) {
  return el("label", { className: "option" },
    el("input", { type: "radio", name: "mode", value, checked }),
    el("span", {}, el("b", { textContent: title }), text));
}

/** The form that starts a new issue. */
export async function composeView(page, { config, query }) {
  const goal = el("textarea", {
    id: "goal", rows: 4, required: true, maxLength: config.max_goal_chars,
    value: query.get("goal") ?? config.default_goal,
  });
  const count = el("span", { className: "muted small" });
  const updateCount = () => { count.textContent = `${goal.value.length} of ${config.max_goal_chars}`; };
  goal.oninput = updateCount;
  updateCount();

  const human = query.get("mode") === "human";
  const problem = el("p", { className: "form-error", hidden: true, attrs: { role: "alert" } });
  const submit = button("Create issue", { type: "submit", variant: "primary" });
  const form = el("form", { className: "panel padded" },
    el("div", { className: "field" },
      el("div", { className: "label-row" }, el("label", { htmlFor: "goal", textContent: "Goal" }), count),
      el("p", { className: "muted small", textContent: "Say what to cover, how often, and who reads it." }),
      goal,
      el("div", { className: "examples" }, el("span", { className: "muted small", textContent: "Examples" }),
        ...EXAMPLES.map(([label, text]) => el("button", {
          type: "button", textContent: label, onclick: () => { goal.value = text; updateCount(); goal.focus(); } })))),
    el("fieldset", { className: "field" },
      el("legend", { textContent: "Mode" }),
      el("div", { className: "options" },
        modeOption("autonomous", "Fully autonomous", "Runs from research to sending on its own.", !human),
        modeOption("human", "Human in the loop", "Waits for you to approve the plan and the finished email.", human))),
    problem,
    el("div", { className: "form-actions" }, submit, el("a", { href: "#/", className: "button", textContent: "Cancel" })));

  form.onsubmit = async (event) => {
    event.preventDefault();
    problem.hidden = true;
    submit.disabled = true;
    try {
      const { run_id: id } = await api("/runs", { goal: goal.value, mode: new FormData(form).get("mode") });
      location.hash = `#/issues/${id}`;
    } catch (error) {
      problem.textContent = error.message;
      problem.hidden = false;
      submit.disabled = false;
    }
  };

  const sources = ["Hacker News", plural(config.feeds.length, "news feed"), ...(config.web_search ? ["web search"] : [])];
  const summary = [
    ["Recipients", el("a", { href: "#/subscribers", textContent: plural(config.subscribers, "subscriber") })],
    ["Stories", `${config.min_stories} to ${config.max_stories}`],
    ["Sources", sources.join(", ")],
    ["Model", config.demo ? "Demo" : config.model],
    ["Sending", "Simulated"],
  ];
  page.append(...[
    pageHeader("New issue"),
    config.demo && el("div", { className: "banner" }, icon("circle-alert"),
      el("p", {}, "Demo mode uses invented stories and ignores your goal and feedback. ",
        el("a", { href: "#/settings", textContent: "Connect a model" }), " to create real issues.")),
    el("div", { className: "with-aside" }, form,
      el("aside", { className: "panel padded" }, el("h2", { textContent: "This issue" }),
        el("dl", { className: "details" }, ...summary.flatMap(([name, value]) =>
          [el("dt", { textContent: name }), el("dd", {}, value)])))),
  ].filter(Boolean));
  goal.focus({ preventScroll: true });
}
