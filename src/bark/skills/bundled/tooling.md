---
name: tooling
description: When to use image, web, research, memory, and Telegram UI tools — read before complex tool workflows.
---

Call `read_skill("tooling")` when you need detailed guidance on tool selection or parameters.

## Images

| Goal | Tool |
|------|------|
| Real photo from the web by topic | `search_images` |
| Known direct image URL | `fetch_image` |
| AI-generated or edited image | `generate_image` |

**`generate_image`**

- Prefer `search_images` or `fetch_image` for real photographs from the web.
- Use `input_images` for image-to-image: editing, style transfer, or combining references. Each entry is a local file path or `http(s)` URL. When the user sends a photo, pass the saved path from their message (e.g. `[Image saved at: ...]`).
- `aspect_ratio`: `1:1`, `16:9`, `9:16`, etc.
- `image_size`: `1K`, `2K`, or `4K` when the configured model supports it.

**`fetch_image`**

Use when you already have a direct image URL — from search results, `firecrawl_page_images`, or a known source.

**`search_images`**

Searches with Firecrawl, downloads the best match, delivers as a Telegram photo.

**`firecrawl_page_images`**

List image URLs on a page after `firecrawl_fetch`; pass a chosen URL to `fetch_image`.

## Web research

**`web_search`** — Quick fact-finding and source discovery via Firecrawl.

**`delegate_research`** — Parallel read-only subagents for sprawling research. Split work into 2–4 self-contained briefs (each must include all context; subagents cannot see this conversation). Each brief should be a paragraph describing what to investigate and what the report should contain. Subagents can only search the web and fetch pages.

Prefer `delegate_research` for multi-angle deep dives (e.g. industry reports), then `web_search` to fill gaps. Pair `web_search` with `firecrawl_fetch` when you need full page text from a result URL.

## Memory recall

**`recall`** — Long-term facts stored with `remember`.

**`recall_conversation`** — Messages from earlier chat sessions. Use when the user asks about past conversations, decisions, or details not in the current session ("what did we decide last week?", "what did I say about X before?"). Not for long-term facts — use `recall` for those.

## Telegram buttons

**`attach_buttons`** — Inline keyboard on this turn's reply. Use for menus, choices, pagination, or simple interactive flows.

Each button needs a short `text` label and an id (`data`, max 61 bytes). When the user taps a button, you receive `[Button pressed: <label> (<data>)]`.

Example rows:

```
[
  [{"text": "Yes", "data": "yes"}, {"text": "No", "data": "no"}],
  [{"text": "More info", "data": "info"}],
]
```
