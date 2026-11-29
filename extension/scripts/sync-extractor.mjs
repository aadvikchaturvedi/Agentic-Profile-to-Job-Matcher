// Compiles the page reader for the Python scraper, so both share one source.
import { readFileSync, writeFileSync } from "node:fs";
import ts from "typescript";

const here = new URL("..", import.meta.url);
const source = readFileSync(new URL("src/lib/extract.ts", here), "utf8");
const { outputText } = ts.transpileModule(source, { compilerOptions: { target: "ES2022", module: "ESNext" } });
const js = outputText.slice(outputText.indexOf("export function extractPage")).replace("export ", "").trim();
writeFileSync(new URL("../backend/new/page_extractor.js", here),
  `// Generated from extension/src/lib/extract.ts by scripts/sync-extractor.mjs. Do not edit.\n(${js})\n`);
