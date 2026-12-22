import { api } from "./api.js";
import { button, confirmDialog, el, emptyState, openDialog, pageHeader, plural, toast } from "./dom.js";
import { icon } from "./icons.js";

/** The people each issue goes to. */
export async function subscribersView(page, { config }) {
  let people = await api("/subscribers");
  const addButton = () => button("Add subscriber", { iconName: "plus", variant: "primary", onclick: openAddDialog });
  const total = el("p", { className: "muted" });
  const header = pageHeader("Subscribers", { actions: config.public ? [] : [addButton()] });
  header.firstChild.append(total);
  const content = el("div", { className: "panel" });
  page.append(header, content);

  async function refresh() {
    people = await api("/subscribers");
    draw();
  }

  function remove(person) {
    confirmDialog({
      title: "Remove subscriber?", text: `${person.email} will not get future issues.`, action: "Remove",
      onConfirm: async () => {
        try {
          await api(`/subscribers/${encodeURIComponent(person.email)}`, null, "DELETE");
          toast(`Removed ${person.email}`);
          await refresh();
        } catch (error) { toast(error.message, true); }
      },
    });
  }

  function openAddDialog() {
    openDialog("Add subscriber", (close) => {
      const problem = el("p", { className: "form-error", hidden: true, attrs: { role: "alert" } });
      const form = el("form", {},
        el("label", { className: "field" }, "Name", el("input", { type: "text", name: "name", maxLength: 100, autocomplete: "off" })),
        el("label", { className: "field" }, "Email", el("input", { type: "email", name: "email", required: true, maxLength: 254, autocomplete: "off" })),
        problem,
        el("div", { className: "dialog-actions" }, button("Cancel", { onclick: close }), button("Add subscriber", { type: "submit", variant: "primary" })));
      form.onsubmit = async (event) => {
        event.preventDefault();
        const person = Object.fromEntries(new FormData(form));
        try {
          await api("/subscribers", person);
          close();
          toast(`Added ${person.email}`);
          await refresh();
        } catch (error) {
          problem.textContent = error.message;
          problem.hidden = false;
        }
      };
      return form;
    });
  }

  function draw() {
    total.textContent = `${plural(people.length, "person", "people")} in ${config.subscribers_file}`;
    if (!people.length) {
      content.replaceChildren(emptyState("No subscribers", "Add at least one person before you create an issue.", !config.public && addButton()));
      return;
    }
    const search = el("input", { type: "search", placeholder: "Search by name or email", attrs: { "aria-label": "Search subscribers" } });
    const body = el("tbody");
    const none = el("p", { className: "no-match muted", textContent: "No subscribers match." });
    search.oninput = () => {
      const term = search.value.trim().toLowerCase();
      const shown = people.filter(({ name, email }) => `${name} ${email}`.toLowerCase().includes(term));
      none.hidden = shown.length > 0;
      body.replaceChildren(...shown.map((person) => el("tr", {},
        el("td", { textContent: person.name || "–" }), el("td", { className: "main-cell", textContent: person.email }),
        el("td", { className: "number" }, !config.public && el("button", {
          type: "button", className: "icon-button", title: "Remove", attrs: { "aria-label": `Remove ${person.email}` },
          onclick: () => remove(person) }, icon("trash-2"))))));
    };
    search.oninput();
    content.replaceChildren(
      el("div", { className: "table-tools" }, el("label", { className: "search" }, icon("search"), search)),
      el("table", { className: "data" }, el("thead", {}, el("tr", {},
        el("th", { textContent: "Name" }), el("th", { textContent: "Email" }), el("th", { attrs: { "aria-label": "Actions" } }))), body),
      none);
  }
  draw();
}
