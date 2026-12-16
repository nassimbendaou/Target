import { readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";

const read = (file) => readFile(new URL(file, import.meta.url), "utf8");
const [template, style, evaluator, ui, raw] = await Promise.all(
  ["demo.html", "demo.css", "evaluator.js", "demo-ui.js", "cases.json"].map(read),
);
const fixtures = JSON.stringify(JSON.parse(raw)).replaceAll("<", "\\u003c");
const script = [evaluator, ui, `startDemo(${fixtures}, evaluateCase);`].join("\n");
if (/<\/script/i.test(script) || /<\/style/i.test(style))
  throw new Error("Unexpected closing tag in bundled source");
const html = template
  .replace("/* DEMO_STYLE */", () => style)
  .replace("/* DEMO_SCRIPT */", () => script);
const output = resolve(process.argv[2] ?? "target-change-contract-demo.html");
await writeFile(output, html, { flag: "wx" });
console.log(output);
