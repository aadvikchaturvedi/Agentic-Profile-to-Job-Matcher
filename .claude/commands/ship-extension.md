---
description: Make this site production grade, deploy it, and ship it as a Manifest V3 Chrome extension
argument-hint: [hosting: cloudflare|vercel] [extension UI: sidepanel|popup]
---

# Ship this site as a production-grade Chrome extension

Arguments: $ARGUMENTS
Defaults if not given: hosting = cloudflare, extension UI = sidepanel.

Work through the phases below in order. Use a task list. At the end of each
phase, give me a short summary and **stop and wait for my "go"** before the next
phase. Never deploy, publish, or delete anything without my explicit yes.

Use these skills/tools when they apply: modern-web-guidance, chrome-extensions,
security-audit, the cloudflare plugin (or Vercel skills), and Claude in Chrome
(browser tools) for live testing. If a needed one isn't installed, tell me the
exact install command instead of guessing.

## Phase 1: Understand the project
- Detect stack, framework, build command, output folder, env vars, and backend/API.
- List what's needed for production and anything that blocks an extension
  (remote scripts, inline scripts, eval, server-side rendering only, etc.).
- Ask me only what you can't work out from the code.

## Phase 2: Make the site production grade
Fix by priority, smallest change that works:
1. Secrets: no hardcoded keys; move to env vars; add `.env.example`; make sure `.env` is gitignored.
2. Errors: handle failed fetches, empty states, loading states; no unhandled promise rejections.
3. Security headers: CSP, X-Content-Type-Options, Referrer-Policy; validate all user input; escape output (no XSS).
4. Performance: Core Web Vitals (LCP, INP, CLS); lazy-load images; remove unused deps.
5. Accessibility: labels, alt text, keyboard navigation, focus states, contrast.
6. SEO basics: title, meta description, Open Graph, sitemap, robots.txt.
7. Responsive: works at 360px, 768px and desktop widths.

Then run the dev server, open it in Chrome, click through every page and form,
read the console, and fix every error and warning. Run the build and tests.
Finish with `/security-review` findings fixed.

## Phase 3: Deploy the site
- Deploy to the chosen host with production env vars.
- Add a `/privacy` page (needed later for the Web Store).
- Open the live URL in Chrome: check console, network errors, and mobile layout.
- Give me the live URL.

## Phase 4: Build the Chrome extension
Create it in `/extension` (keep the site code untouched where possible):
- Manifest V3. Bundle the built frontend **locally**: no remote code, no CDN
  scripts, no `eval`, no inline scripts.
- UI as a side panel or popup (per arguments), reusing the site's components/build.
- Call the deployed API for data. `host_permissions` only for my API domain.
- Minimum permissions; justify each one in a comment in your summary.
  No `<all_urls>`, `tabs`, or `scripting` unless truly needed.
- Service worker: no long-lived state; use `chrome.storage` and `chrome.alarms`
  instead of globals, `setTimeout` and `setInterval`.
- Icons at 16, 32, 48 and 128 px.
- A build script (e.g. `npm run build:extension`) that outputs a loadable folder and a zip.

Then tell me to load it via `chrome://extensions` → Developer mode → Load unpacked,
and once I confirm, test it with the browser tools: open the UI, run every main
flow, and check the service worker and UI consoles. Fix all errors.

## Phase 5: Audit before release
- Run `/security-review` on all changes.
- Run the security-audit skill on the repo (site + extension).
- Fix all verified high/critical findings. Especially check for: exposed keys,
  XSS, over-broad permissions, remote code, insecure messaging between
  content scripts and the service worker.
- Re-run build and tests.

## Phase 6: Chrome Web Store package
Create `STORE_LISTING.md` with:
- Name, short description (max 132 chars), full description.
- Single-purpose statement.
- Justification for every permission and host permission.
- Data usage disclosure answers.
- Privacy policy text (and confirm it's live at `/privacy`).
- Screenshot list (1280×800) and promo tile (440×280) to capture.

Produce the final zip and give me the exact manual steps to submit it on the
Chrome Web Store Developer Dashboard. Do not submit anything yourself.

## Final report
The live site URL, the zip path, the permissions used and why, the
security findings fixed, and anything left for me to do.