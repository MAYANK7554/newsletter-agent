import { el, pageHeader, plural } from "./dom.js";
import { icon } from "./icons.js";

const PROVIDERS = { google: "Google Gemini", openai: "OpenAI", anthropic: "Anthropic Claude", xai: "xAI Grok", ollama: "Ollama (local)", demo: "Demo" };

const state = (on, yes, no) => el("span", { className: on ? "status sent" : "status cancelled" }, icon(on ? "circle-check" : "ban"), on ? yes : no);

function section(title, text, rows) {
  return el("section", { className: "setting" },
    el("div", {}, el("h2", { textContent: title }), el("p", { className: "muted", textContent: text })),
    el("dl", { className: "panel" }, ...rows.map(([name, value]) =>
      el("div", {}, el("dt", { textContent: name }), el("dd", {}, value)))));
}

/** What the app is configured to do. Values come from .env, so they are read-only here. */
export async function settingsView(page, { config }) {
  page.append(
    pageHeader("Settings"),
    el("div", { className: "banner info" }, icon("file-text"),
      el("p", {}, "These values come from the ", el("code", { textContent: ".env" }), " file. Edit it and restart the app to change them.")));
  if (config.demo) {
    page.append(el("section", { className: "panel padded connect" },
      el("h2", { textContent: "Connect a model" }),
      el("ol", {},
        el("li", {}, "Get a free key from ", el("a", { href: "https://aistudio.google.com/apikey", target: "_blank", rel: "noopener", textContent: "Google AI Studio" }), "."),
        el("li", {}, "Open ", el("code", { textContent: ".env" }), " and set ", el("code", { textContent: "GOOGLE_API_KEY" }), "."),
        el("li", {}, "Restart the app."))));
  }
  page.append(
    section("Model", "Plans, writes and reviews each issue.", [
      ["Provider", PROVIDERS[config.provider]],
      ["Model", config.demo ? "Rule-based stand-in" : config.model],
      ["Request limit", config.requests_per_minute ? `${config.requests_per_minute} per minute` : "None"],
      ...Object.entries(config.keys).map(([name, set]) => [PROVIDERS[name], state(set, "Key added", "No key")]),
    ]),
    section("News sources", "Where the agent looks for stories.", [
      ["Hacker News", state(true, "On")],
      ...config.feeds.map((url) => [new URL(url).hostname.replace(/^www\./, ""), state(true, "On")]),
      ["Web search (Tavily)", state(config.web_search, "On", "No key")],
    ]),
    section("Quality rules", "What a draft must meet before it is sent.", [
      ["Stories per issue", `${config.min_stories} to ${config.max_stories}`],
      ["Lowest passing score", `${config.passing_score} out of 10`],
      ["Automatic revisions", `Up to ${config.max_revisions}`],
    ]),
    section("Delivery", "Who the email comes from and where files are kept.", [
      ["Sending", "Simulated"],
      ["Sender", config.sender],
      ["Subscribers", el("a", { href: "#/subscribers", textContent: plural(config.subscribers, "person", "people") })],
      ["Saved issues", el("code", { textContent: config.output_dir })],
    ]));
}
