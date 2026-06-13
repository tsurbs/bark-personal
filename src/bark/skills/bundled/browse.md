---
name: browse
description: Interact with web pages via a real browser when reading or scraping is not enough.
---

Use this skill when the task needs a live browser session — not for plain page reading.

## When to use

- Logins, authenticated sessions, or cookie-dependent pages
- Multi-step flows (wizards, checkout paths, nested navigation)
- Forms that need typing, clicking, or file uploads
- JavaScript-heavy apps where `firecrawl_fetch` returns empty or stale content

## When not to use

- Reading articles, docs, or static pages → `firecrawl_fetch` or `web_search`
- Quick fact lookup or link discovery → `web_search`

## Workflow

1. `open_browser` — start a session (requires `BROWSER_CDP_URL` and the browserless container).
2. `browser_navigate` — go to the target URL.
3. `browser_snapshot` — inspect the page structure and element refs **before every action**.
4. `browser_click` / `browser_type` — interact using refs from the latest snapshot.
5. `browser_screenshot` — share visual state with the owner when helpful.
6. `close_browser` — release the session when finished or if switching tasks.

Repeat snapshot → act as the page changes. Never click or type from memory of an old snapshot.

## Cautions

- Always `browser_snapshot` immediately before clicking or typing.
- Ask the owner before submitting forms that purchase, send, delete, or post on their behalf.
- Sessions auto-close after an idle timeout; save progress or screenshots if a flow is long.
