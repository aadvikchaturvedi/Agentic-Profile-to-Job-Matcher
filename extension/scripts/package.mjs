// Checks the build against the store's rules, then zips it.
import { readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join, relative } from "node:path";
import { zipSync } from "fflate";

const root = "dist";
const files = {};
(function walk(dir) {
  for (const name of readdirSync(dir).sort()) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) walk(path);
    else files[relative(root, path).replaceAll("\\", "/")] = readFileSync(path);
  }
})(root);

const fail = (why) => {
  console.error(`Not packaged: ${why}`);
  process.exit(1);
};
const manifest = JSON.parse(files["manifest.json"]);
const { version } = JSON.parse(readFileSync("package.json"));
if (manifest.version !== version) fail("manifest and package.json versions differ");
if (manifest.description.length > 132) fail("description is over 132 characters");
if (manifest.host_permissions || manifest.content_scripts) fail("unexpected site access");
if (manifest.permissions.join() !== "activeTab,scripting,sidePanel,storage") fail("permissions changed");
for (const icon of Object.values(manifest.icons)) if (!files[icon]) fail(`missing ${icon}`);
for (const [name, data] of Object.entries(files)) {
  if (/(^|\/)(\.|node_modules)|\.(map|env|db|pem|key|ts|tsx)$/.test(name)) fail(`${name} must not ship`);
  const text = /\.(m?js|html)$/.test(name) ? data.toString() : "";
  if (/\beval\(|\bnew Function\(|importScripts\(/.test(text)) fail(`${name} evaluates code`);
  if (/<script[^>]*\ssrc=["']https?:|<script(?![^>]*\ssrc=)[^>]*>|\son\w+=["']/.test(name.endsWith(".html") ? text : "")) fail(`${name} has inline or remote script`);
  if (/\bimport\(\s*["'`]https?:/.test(text)) fail(`${name} imports remote code`);
}
const out = `job-extract-${version}.zip`;
writeFileSync(out, zipSync(Object.fromEntries(Object.entries(files).map(([n, d]) => [n, [new Uint8Array(d), { mtime: new Date("2026-01-01") }]])), { level: 9 }));
console.log(`${out}: ${Object.keys(files).length} files, ${(statSync(out).size / 1024).toFixed(0)} KB`);
