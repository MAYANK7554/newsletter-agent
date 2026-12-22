import { api } from "./api.js";
import { button, confirmDialog, el, plural, toast } from "./dom.js";
import { icon } from "./icons.js";

/** The panel that asks for a decision when a human-in-the-loop run pauses. */
export function approvalPanel(runId, request, config) {
  const panel = el("section", { className: "panel approval", attrs: { "aria-label": "Your approval" } });

  async function decide(decision) {
    const controls = panel.querySelectorAll("button, input, textarea");
    controls.forEach((control) => { control.disabled = true; });
    try {
      await api(`/runs/${runId}/decision`, decision);
      panel.remove();
    } catch (error) {
      toast(error.message, true);
      controls.forEach((control) => { control.disabled = false; });
    }
  }

  const stop = button("Stop run", {
    variant: "quiet",
    onclick: () => confirmDialog({
      title: "Stop this run?", text: "Nothing will be sent, and the run can't be resumed.", action: "Stop run",
      onConfirm: () => decide({ action: "cancel" }),
    }),
  });

  if (request.kind === "plan") panel.append(planForm(request.plan, decide, stop));
  else panel.append(...draftDecision(request, config, decide, stop));
  return panel;
}

function heading(title, text) {
  return el("div", { className: "approval-title" }, icon("clock"),
    el("div", {}, el("h2", { textContent: title }), el("p", { className: "muted", textContent: text })));
}

function field(label, name, value, { wide = false, tag = "input", hint, ...props } = {}) {
  return el("label", { className: wide ? "field wide" : "field" }, label,
    hint && el("span", { className: "muted small", textContent: hint }),
    el(tag, { ...(tag === "input" && { type: "text" }), name, value, required: true, ...props }));
}

function planForm(plan, decide, stop) {
  const form = el("form", {},
    el("div", { className: "approval-bar" }, heading("Approve the plan", "Edit anything you like. Research starts once you approve."),
      el("div", { className: "actions" }, stop, button("Approve plan", { type: "submit", variant: "primary" }))),
    el("div", { className: "fields" },
      field("Newsletter name", "newsletter_name", plan.newsletter_name),
      field("Topic", "topic", plan.topic),
      field("Audience", "audience", plan.audience, { wide: true }),
      field("Tone", "tone", plan.tone),
      field("Days to look back", "lookback_days", plan.lookback_days, { type: "number", min: 1, max: 30 }),
      field("Searches", "search_queries", plan.search_queries.join("\n"),
        { wide: true, tag: "textarea", rows: Math.max(4, plan.search_queries.length), hint: "One per line, two to four words each." })));
  form.onsubmit = (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(form));
    decide({
      action: "approve",
      plan: {
        ...values,
        lookback_days: Number(values.lookback_days),
        search_queries: values.search_queries.split("\n").map((line) => line.trim()).filter(Boolean),
      },
    });
  };
  return form;
}

function draftDecision({ issues }, config, decide, stop) {
  const feedback = el("textarea", { id: "feedback", rows: 3, maxLength: 2000, required: true });
  const changes = el("form", { className: "changes", hidden: true },
    el("label", { htmlFor: "feedback", textContent: "What should change?" }), feedback,
    el("div", { className: "form-actions" }, button("Revise draft", { type: "submit", variant: "primary" }),
      button("Cancel", { onclick: () => { changes.hidden = true; } })));
  changes.onsubmit = (event) => {
    event.preventDefault();
    if (feedback.value.trim()) decide({ action: "revise", feedback: feedback.value.trim() });
  };
  return [
    el("div", { className: "approval-bar" },
      heading("Approve the email", "Read it below, then send it or ask for changes."),
      el("div", { className: "actions" }, stop,
        button("Request changes", { onclick: () => { changes.hidden = false; feedback.focus(); } }),
        button(`Send to ${plural(config.subscribers, "subscriber")}`, {
          variant: "primary", iconName: "send", onclick: () => decide({ action: "approve" }) }))),
    changes,
    issues.length > 0 && el("ul", { className: "open-issues" }, ...issues.map((issue) => el("li", { textContent: issue }))),
  ].filter(Boolean);
}
