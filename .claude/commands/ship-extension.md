---
description: Ship Job Extract as a free, serverless browser extension
argument-hint: [phase number to resume from]
---

# Ship Job Extract as a free browser extension

Arguments: $ARGUMENTS

Everything runs inside `extension/` on the user's computer. No server, hosting,
API keys or paid services. The Python backend and frontend-next are kept but
unused. After each phase, summarize and **stop for my "go"**. Never deploy, push,
publish, or delete without my explicit yes. No co-author lines in commits.

## Phase 4: Build (`npm run build:extension` in `extension/`)
Manifest V3 side panel; permissions exactly activeTab, scripting, sidePanel,
storage. I load it unpacked and confirm the toolbar click works.

## Phase 5: Audit
/security-review and the security-audit skill on `extension/`; fix verified
high/critical findings and rerun all tests.

## Phase 6: Package
CHROMEWEBSTORE.md listing, privacy page in `docs/` for GitHub Pages, screenshots
(1280x800), final zip, and submission steps for Edge Add-ons (free), GitHub
Releases (free) and the Chrome Web Store (one-time fee). Do not submit anything.
