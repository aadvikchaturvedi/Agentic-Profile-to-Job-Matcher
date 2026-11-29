---
description: Ship Job Extract as a Chrome extension with a Fly-hosted backend
argument-hint: [phase number to resume from]
---

# Ship Job Extract as a Chrome extension

Arguments: $ARGUMENTS

The product is ONLY a Chrome extension that a stranger can install from the Web
Store and use with no setup. Only the backend is hosted, on Fly. No hosted web
frontend. Phases 1 and 2 are done. After each phase, give a short summary and
**stop for my "go"**. Never deploy, push, publish, or delete without my explicit
yes. No co-author lines in commits.

Use modern-web-guidance, chrome-extensions, security-audit and Claude in Chrome.

## Phase 3: Backend production-ready on Fly (don't deploy)
Docker and fly.toml fixed, secrets only from `fly secrets`, per-browser queues,
abuse limits, `DELETE /me`, `GET /health`, `/privacy`, CORS limited to the
extension plus localhost in dev. Build, type check, mypy and pytest pass. Give
the exact Fly commands.

## Phase 4: The extension as a product
Build in `/extension` with Vite, Manifest V3, reusing the existing components.
- Side panel, opened from the toolbar icon. All code local: no remote or inline
  scripts, no eval.
- Permissions: sidePanel, storage, host_permissions for the Fly API only.
- Browser ID in chrome.storage.local.
- Onboarding; loading, empty, error (retry), offline, rate-limited and
  backend-down states; run progress with cancel; scannable results with copy and
  export; settings with replace resume, "Delete my data" (calls DELETE /me and
  clears storage, confirmed) and the privacy link.
- Keyboard accessible, visible focus, ARIA labels, system light/dark theme.
- Stateless service worker. Icons 16/32/48/128, name, version.
- `npm run build:extension` outputs dist and a zip.
Then have me load it unpacked against a local backend, and test every flow,
including the service worker and side panel consoles.

## Phase 5: Deploy the backend and audit
After my yes: deploy to Fly, set the real extension ID in CORS, point the
production build at Fly. Run /security-review and security-audit on backend and
extension, fix verified high/critical findings, test end to end against live.

## Phase 6: Chrome Web Store package
`STORE_LISTING.md`: name, short description (max 132 chars), full description,
single purpose, justification per permission, data-usage answers, privacy URL
(Fly `/privacy`), screenshots (1280x800) and promo tile (440x280) to capture.
Final zip and submission steps. Do not submit anything.
