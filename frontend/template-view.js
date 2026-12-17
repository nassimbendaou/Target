import { icon } from "./icons.js";
import { groupTemplates } from "./template-groups.js";

const get = (id) => document.getElementById(id);
const starter = get("template-new");
const dialog = get("template-editor");
const form = get("template-form");
const groupBy = get("template-group-by");
const errorLabel = get("editor-error");
const fields = get("editor-fields");
const confirmation = get("template-archive-confirmation");
const scheduleImpact = get("template-schedule-impact");
const field = (name) => form.elements.namedItem(name);

function node(tag, content, className = "") {
  const item = document.createElement(tag);
  item.textContent = content;
  item.className = className;
  return item;
}

function notice(id, message, error = false) {
  const element = get(id);
  element.textContent = message;
  element.hidden = !message;
  element.classList.toggle("error", error);
}

export function createTemplateView({
  api,
  canManage,
  canRun,
  launch,
  refresh,
}) {
  let catalog;
  let editing;
  let pending = false;
  let generation = 0;
  let revealingArchive = false;

  function render(value = catalog) {
    catalog = value;
    starter.hidden = !canManage() || !catalog;
    const container = get("template-catalog");
    container.replaceChildren();
    if (!catalog) {
      get("template-count").textContent = "Loading templates…";
      groupBy.disabled = true;
      return;
    }
    groupBy.disabled = false;
    const byInventory = groupBy.value === "inventory";
    container.classList.toggle("by-inventory", byInventory);
    const groups = groupTemplates(catalog.templates, groupBy.value);
    const names = new Map(
      catalog.playbooks.map((play) => [play.id, play.name]),
    );
    const custom = catalog.templates.filter(
      (template) => template.kind === "custom",
    ).length;
    get("template-count").textContent =
      `${catalog.templates.length} templates · ${custom} custom`;
    for (const group of groups) {
      const section = node("section", "", "template-group");
      const heading = node("h2", group.label);
      const count = node(
        "span",
        `${group.templates.length}`,
        "template-group-count",
      );
      count.setAttribute("aria-hidden", "true");
      heading.append(count);
      const cards = node("div", "", "template-grid");
      for (const template of group.templates) {
        const card = node("article", "", "panel template-card");
        card.dataset.templateId = template.id;
        const isCustom = template.kind === "custom";
        const canEdit = isCustom && canManage();
        const type = node(
          "p",
          isCustom ? "CUSTOM" : "BUILT-IN",
          `template-type${isCustom ? " custom" : ""}`,
        );
        const title = node("h3", template.name);
        title.dir = "auto";
        type.prepend(icon(isCustom ? "aperture" : "templates"));
        card.append(type, title);
        if (template.description) {
          const description = node(
            "p",
            template.description,
            "intro template-description",
          );
          description.dir = "auto";
          card.append(description);
        }
        const detail = node("dl", "", "template-facts");
        const values = [
          ["Playbook", names.get(template.playbook_id) || "Not approved"],
          [
            byInventory ? "Workflow group" : "Inventory",
            byInventory ? template.group : template.inventory.name,
          ],
          [
            "Target group",
            `${template.target_group} · ${template.target_hosts.length} host`,
          ],
        ];
        for (const [label, text] of values) {
          const value = node("dd", text);
          if (label === "Target group" && template.available) {
            const link = node("a", text, "template-inventory-link");
            link.href = "#inventory";
            link.setAttribute(
              "aria-label",
              `Inspect inventory for ${template.name}: ${text}`,
            );
            value.replaceChildren(link);
          }
          detail.append(node("dt", label), value);
        }
        card.append(detail);
        if (!template.available)
          card.append(
            node(
              "p",
              isCustom && !canEdit
                ? "Inputs are no longer approved. An administrator must review them before this template can run."
                : "Inputs are no longer approved. Edit the template before running it.",
              "template-unavailable",
            ),
          );
        const actions = node("div", "", "template-actions");
        const run = node("button", "Run template", "primary-button");
        run.type = "button";
        run.prepend(icon("execute"));
        run.dataset.templateRun = template.id;
        run.dataset.unavailable = String(!template.available);
        run.setAttribute("aria-label", `Run template: ${template.name}`);
        run.disabled = !template.available || !canRun();
        run.addEventListener("click", () => launch(template.id));
        actions.append(run);
        if (canEdit) {
          const edit = node("button", "Edit", "secondary-button");
          edit.type = "button";
          edit.prepend(icon("edit"));
          edit.dataset.templateEdit = template.id;
          edit.setAttribute("aria-label", `Edit ${template.name}`);
          edit.addEventListener("click", () => open(template));
          actions.append(edit);
        }
        card.append(actions);
        cards.append(card);
      }
      section.append(heading, cards);
      container.append(section);
    }
  }

  function options(select, choices, current = "") {
    select.replaceChildren(
      new Option("Choose…", "", false, true),
      ...choices.map(({ id, name }) => new Option(name, id)),
    );
    if (choices.some(({ id }) => id === current)) select.value = current;
    else if (!current && choices.length === 1) select.value = choices[0].id;
  }

  function setTarget(value = "") {
    const target = catalog.template_targets.find(
      ({ inventory_id }) => inventory_id === field("inventory_id").value,
    );
    options(
      field("target_group"),
      (target?.groups || []).map((id) => ({ id, name: id })),
      value,
    );
  }

  function showScheduleImpact() {
    const values = [
      field("playbook_id").value,
      field("inventory_id").value,
      field("target_group").value,
    ];
    const saved = editing && [
      editing.playbook_id,
      editing.inventory.id,
      editing.target_group,
    ];
    const changed = Boolean(
      saved &&
      !revealingArchive &&
      values.every(Boolean) &&
      values.some((value, index) => value !== saved[index]),
    );
    const message = changed
      ? "If this template has linked schedules, saving will pause future launches until you review and re-enable them. Queued and running jobs are unchanged."
      : "";
    if (scheduleImpact.textContent !== message)
      scheduleImpact.textContent = message;
    scheduleImpact.hidden = !changed;
  }

  function archiveView(reveal) {
    revealingArchive = reveal;
    showScheduleImpact();
    confirmation.hidden = !reveal;
    get("template-save").hidden = reveal;
    get("template-archive").hidden = !editing || reveal;
    if (reveal) get("template-keep").focus();
  }

  function open(template = null) {
    if (pending || !canManage() || !catalog) return;
    editing = template;
    notice("editor-error", "");
    get("template-editor-title").textContent = template
      ? "Edit template"
      : "New template";
    form.reset();
    for (const key of ["name", "group", "description"])
      field(key).value = template?.[key] || "";
    const groups = [
      ...new Set(catalog.templates.map(({ group }) => group)),
    ].sort();
    get("template-group-options").replaceChildren(
      ...groups.map((group) => new Option(group)),
    );
    options(field("playbook_id"), catalog.playbooks, template?.playbook_id);
    options(
      field("inventory_id"),
      catalog.inventories.filter(({ id }) =>
        catalog.template_targets.some(
          ({ inventory_id }) => inventory_id === id,
        ),
      ),
      template?.inventory.id,
    );
    setTarget(template?.target_group);
    archiveView(false);
    dialog.showModal();
    field("name").focus();
  }

  function busy(value) {
    pending = value;
    fields.disabled = value;
    for (const button of dialog.querySelectorAll("button"))
      button.disabled = value;
  }

  async function save(archive = false) {
    if (pending || !canManage() || !dialog.open) return;
    const edited = editing;
    const version = generation;
    const data = archive
      ? { version: edited.version }
      : Object.fromEntries(new FormData(form));
    if (edited && !archive) data.version = edited.version;
    const path = edited
      ? `/api/templates/${encodeURIComponent(edited.id)}`
      : "/api/templates";
    notice("editor-error", "");
    busy(true);
    try {
      const response = await api(archive ? `${path}/archive` : path, {
        method: edited && !archive ? "PUT" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });
      const result = await response.json();
      if (!response.ok)
        throw new Error(result.error || "Could not save this template");
      if (version !== generation) return;
      dialog.close();
      try {
        await refresh();
      } catch {
        if (version === generation)
          notice(
            "template-notice",
            "Change saved. Reload the page to update this list.",
            true,
          );
        return;
      }
      if (version !== generation) return;
      notice(
        "template-notice",
        archive
          ? "Template archived. Its run history was kept."
          : edited
            ? "Template updated."
            : "Template created.",
      );
      const destination = [
        ...document.querySelectorAll("[data-template-edit]"),
      ].find((button) => button.dataset.templateEdit === result.id);
      (destination || starter).focus();
    } catch (error) {
      if (version === generation) {
        notice("editor-error", error.message, true);
        if (revealingArchive) archiveView(false);
      }
    } finally {
      if (version === generation) busy(false);
    }
  }

  function failed(message) {
    if (!catalog) get("template-count").textContent = "Templates unavailable";
    notice("template-notice", `Could not load templates. ${message}`, true);
  }

  get("template-reload").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const version = generation;
    button.disabled = true;
    if (!catalog) get("template-count").textContent = "Loading templates…";
    notice("template-notice", "");
    try {
      await refresh();
    } catch (error) {
      if (version === generation) failed(error.message);
    } finally {
      button.disabled = false;
    }
  });

  function clear() {
    generation++;
    busy(false);
    if (dialog.open) dialog.close();
    editing = null;
    form.reset();
    for (const key of [
      "name",
      "group",
      "description",
      "playbook_id",
      "inventory_id",
      "target_group",
    ])
      field(key).value = "";
    get("template-group-options").replaceChildren();
    showScheduleImpact();
    notice("editor-error", "");
    notice("template-notice", "");
    catalog = null;
    render(null);
  }

  starter.addEventListener("click", () => open());
  groupBy.addEventListener("change", () => render());
  field("inventory_id").addEventListener("change", () => {
    setTarget();
    showScheduleImpact();
  });
  for (const name of ["playbook_id", "target_group"])
    field(name).addEventListener("change", showScheduleImpact);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!revealingArchive) save();
  });
  get("template-archive").addEventListener("click", () => archiveView(true));
  get("template-confirm-archive").addEventListener("click", () => save(true));
  get("template-keep").addEventListener("click", () => {
    archiveView(false);
    get("template-archive").focus();
  });
  dialog.addEventListener("cancel", (event) => {
    if (pending) event.preventDefault();
  });
  for (const id of ["editor-close", "editor-cancel"])
    get(id).addEventListener("click", () => dialog.close());
  return { render, clear, failed };
}
