import { icon } from "./icons.js";

/** Build an element. Strings are always added as text, never parsed as HTML. */
export function el(tag, props = {}, ...children) {
  const { dataset, attrs = {}, ...rest } = props;
  const node = Object.assign(document.createElement(tag), rest);
  Object.assign(node.dataset, dataset);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  node.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

export function button(label, { iconName, variant = "", ...props } = {}) {
  return el("button", { type: "button", className: `button ${variant}`, ...props }, iconName && icon(iconName), label);
}

export function linkButton(label, href, { iconName, variant = "", ...props } = {}) {
  return el("a", { href, className: `button ${variant}`, ...props }, iconName && icon(iconName), label);
}

export function pageHeader(title, { description, actions = [] } = {}) {
  document.title = `${title} | Newsletter Agent`;
  return el("div", { className: "page-header" },
    el("div", {}, el("h1", { textContent: title }), description && el("p", { className: "muted", textContent: description })),
    el("div", { className: "actions" }, ...actions));
}

export function emptyState(title, text, action) {
  return el("div", { className: "empty" }, el("h2", { textContent: title }), el("p", { className: "muted", textContent: text }), action || "");
}

export function toast(message, isError = false) {
  const note = el("p", { className: isError ? "toast bad" : "toast" }, icon(isError ? "circle-alert" : "circle-check"), message);
  document.getElementById("toasts").append(note);
  setTimeout(() => note.remove(), isError ? 7000 : 3500);
}

/** Open a modal. `build` receives a close function and returns the content. */
export function openDialog(title, build) {
  const dialog = el("dialog", { attrs: { "aria-label": title } });
  const close = () => dialog.close();
  dialog.append(el("h2", { textContent: title }), build(close));
  dialog.addEventListener("close", () => dialog.remove());
  dialog.addEventListener("click", (event) => { if (event.target === dialog) close(); });
  document.body.append(dialog);
  dialog.showModal();
}

/** Ask before something that can't be undone. */
export function confirmDialog({ title, text, action, onConfirm }) {
  openDialog(title, (close) => el("div", {},
    el("p", { className: "muted", textContent: text }),
    el("div", { className: "dialog-actions" },
      button("Cancel", { onclick: close }),
      button(action, { variant: "danger", onclick: () => { close(); onConfirm(); } }))));
}

const STATUS = {
  running: ["In progress", "loader-circle"],
  waiting: ["Needs approval", "clock"],
  sent: ["Sent (simulated)", "circle-check"],
  held: ["Held back", "circle-alert"],
  cancelled: ["Stopped", "ban"],
  failed: ["Failed", "circle-x"],
};

export function statusLabel(status) {
  const [label, name] = STATUS[status];
  return el("span", { className: `status ${status}` }, icon(name), label);
}

export const MODES = { autonomous: "Fully autonomous", human: "Human in the loop" };

export const capitalize = (text) => text[0].toUpperCase() + text.slice(1);
export const average = (scores) => {
  const values = Object.values(scores);
  return values.reduce((sum, value) => sum + value, 0) / values.length;
};
export const plural = (count, one, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;

/** Run ids start with the creation time in UTC: 20261222-111730-… */
export function createdAt(id) {
  const [, year, month, ...rest] = id.match(/^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)/).map(Number);
  return new Date(Date.UTC(year, month - 1, ...rest));
}

export function formatDate(date) {
  const time = date.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  const today = new Date();
  const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
  if (date.toDateString() === today.toDateString()) return `Today, ${time}`;
  if (date.toDateString() === yesterday.toDateString()) return `Yesterday, ${time}`;
  const year = date.getFullYear() === today.getFullYear() ? undefined : "numeric";
  return `${date.toLocaleDateString(undefined, { day: "numeric", month: "short", year })}, ${time}`;
}

export function formatDay(value) {
  return value ? new Date(value).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
}

export function formatDuration(milliseconds) {
  const seconds = Math.max(0, Math.round(milliseconds / 1000));
  if (seconds < 1) return "<1s";
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}
