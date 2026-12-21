const origins = new Map([
  ["builtin", "Provided"],
  ["custom", "Custom"],
]);

export function templateOptionLabels(templates) {
  const groups = new Map();
  for (const template of templates) {
    const group = groups.get(template.name) ?? [];
    group.push(template);
    groups.set(template.name, group);
  }

  const labels = new Map();
  const used = new Set();
  for (const [name, group] of groups) {
    if (group.length !== 1) continue;
    labels.set(group[0].id, name);
    used.add(name);
  }
  for (const [name, group] of groups) {
    if (group.length < 2) continue;
    const counts = new Map();
    for (const { kind } of group) {
      const origin = origins.get(kind);
      counts.set(origin, (counts.get(origin) ?? 0) + 1);
    }
    for (const { kind, id } of group) {
      const origin = origins.get(kind);
      let label = origin ? `${name} · ${origin}` : name;
      if (!origin || counts.get(origin) > 1) label += ` · ${id}`;
      while (used.has(label)) label += ` · ${id}`;
      labels.set(id, label);
      used.add(label);
    }
  }
  return templates.map(({ id }) => [id, labels.get(id)]);
}

export function replaceTemplateOptions(select, templates, selected) {
  const entries = templateOptionLabels(templates);
  const placeholder = new Option("Choose a template…", "");
  placeholder.disabled = true;
  select.replaceChildren(
    placeholder,
    ...entries.map(([id, label]) => new Option(label, id)),
  );
  select.value = entries.some(([id]) => id === selected) ? selected : "";
}
