// Presentation labels and inventory identity represent different groupings.
export function groupTemplates(templates, mode) {
  const inventoryMode = mode === "inventory";
  const groups = new Map();
  for (const template of templates) {
    const key = inventoryMode ? template.inventory.id : template.group;
    if (!groups.has(key))
      groups.set(key, {
        label: inventoryMode ? template.inventory.name : template.group,
        templates: [],
      });
    groups.get(key).templates.push(template);
  }
  for (const group of groups.values())
    group.templates.sort(
      (a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id),
    );
  return [...groups.values()].sort((a, b) => a.label.localeCompare(b.label));
}
