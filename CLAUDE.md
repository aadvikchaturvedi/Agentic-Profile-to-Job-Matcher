@AGENTS.md

# Project rules
 
## General
- Prefer the simplest solution that works. No unrequested abstractions or dependencies.
- Never hardcode secrets. Use env vars, keep `.env` gitignored, and maintain `.env.example`.
- Never deploy, publish, push, or delete without my explicit yes.
- Every commit and PR is authored by the repo owner only. Never set Claude as author or committer, and never add co-author lines, session links, or "Generated with" text. If the git identity isn't the owner's, stop and ask before committing.
- After any change: run the build and tests and fix failures before saying it's done.
## Web (follow modern-web-guidance)
- Use modern native web APIs over legacy polyfills and libraries.
- Ship CSP and security headers; validate input, escape output.
- Keep Core Web Vitals healthy (LCP, INP, CLS); lazy-load heavy assets.
- Accessible by default: labels, alt text, keyboard nav, visible focus.
- After UI changes, check in Chrome (browser tools): no console errors, and works at mobile width.
## Chrome extension (follow chrome-extensions)
- Manifest V3 only. All code bundled locally: no remote scripts, `eval`, or inline scripts.
- Least-privilege permissions; `host_permissions` only for our own API domain.
- Service worker is stateless: use `chrome.storage` and `chrome.alarms`, not globals or timers.
- Treat messages from content scripts as untrusted; validate them.
## Before commit / release
- Before every commit: run `/security-review` and fix real findings.
- Before every release: run the security-audit skill and fix verified high/critical issues.