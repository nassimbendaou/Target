const svgNamespace = "http://www.w3.org/2000/svg";

// All callers supply a fixed symbol name; icons never carry accessible text.
export function icon(name, classes = "icon") {
  const svg = document.createElementNS(svgNamespace, "svg");
  svg.setAttribute("class", classes);
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const use = document.createElementNS(svgNamespace, "use");
  use.setAttribute("href", "/target-symbols.svg#" + name);
  svg.append(use);
  return svg;
}
