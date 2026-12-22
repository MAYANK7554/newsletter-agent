import { api } from "./api.js";
import { composeView } from "./compose.js";
import { el, emptyState, linkButton } from "./dom.js";
import { icon } from "./icons.js";
import { issueView } from "./issue.js";
import { issuesView } from "./issues.js";
import { settingsView } from "./settings.js";
import { subscribersView } from "./subscribers.js";

const NAV = [
  ["#/", "Issues", "mail"],
  ["#/subscribers", "Subscribers", "users"],
  ["#/settings", "Settings", "settings"],
];
const ROUTES = [
  [/^\/$/, issuesView, "#/"],
  [/^\/new$/, composeView, "#/"],
  [/^\/issues\/([\w-]+)$/, issueView, "#/"],
  [/^\/subscribers$/, subscribersView, "#/subscribers"],
  [/^\/settings$/, settingsView, "#/settings"],
];

let leave = null;

/** Show the page for the current address. Each view may return a clean-up function. */
async function route() {
  leave?.();
  leave = null;
  const [path, query = ""] = (location.hash.slice(1) || "/").split("?");
  const [pattern, view, section] = ROUTES.find(([candidate]) => candidate.test(path)) ?? [];

  for (const link of document.querySelectorAll("#nav a")) {
    if (link.getAttribute("href") === section) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  // A view that is still loading when the person moves on writes to a detached page, harmlessly.
  const page = el("div", { className: "page" });
  document.getElementById("main").replaceChildren(page);
  window.scrollTo(0, 0);
  if (!view) {
    page.append(emptyState("Page not found", "This address doesn't match anything in the app.", linkButton("Go to issues", "#/")));
    return;
  }
  try {
    const config = await api("/config");
    showModel(config);
    const cleanUp = await view(page, { config, params: path.match(pattern).slice(1), query: new URLSearchParams(query) });
    if (page.isConnected) leave = cleanUp;
    else cleanUp?.();
  } catch (error) {
    page.replaceChildren(emptyState("This page could not load", error.message,
      el("button", { className: "button", textContent: "Try again", onclick: route })));
  }
}

function showModel(config) {
  document.getElementById("model").replaceChildren(
    el("b", { textContent: config.demo ? "Demo mode" : config.model }),
    config.demo
      ? el("a", { href: "#/settings", textContent: "Connect a model" })
      : el("span", { textContent: `Connected through ${config.provider}` }));
}

document.getElementById("nav").append(...NAV.map(([href, label, name]) => el("a", { href }, icon(name), label)));
document.addEventListener("click", ({ target }) => {
  for (const menu of document.querySelectorAll("details.menu[open]")) {
    if (!menu.contains(target) || target.closest(".menu a")) menu.open = false;
  }
});
document.addEventListener("keydown", ({ key }) => {
  if (key === "Escape") document.querySelectorAll("details.menu[open]").forEach((menu) => { menu.open = false; });
});
document.querySelector(".skip").addEventListener("click", (event) => {
  event.preventDefault();
  document.getElementById("main").focus();
});
window.addEventListener("hashchange", route);
route();
