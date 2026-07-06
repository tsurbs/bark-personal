---
name: tooling
description: When to use image, web, research, memory, and UI tools — read before complex tool workflows.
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

Use when you already have a direct image URL — from search results, `firecrawl_fetch(include_images=True)`, or a known source.

**`search_images`**

Searches with Firecrawl, downloads the best match, delivers as a chat photo.

## Web research

**`web_search`** — Quick fact-finding and source discovery via Firecrawl.

**`firecrawl_fetch`** — Scrape page text. Set `include_images=True` to also list image URLs on the page; pass a chosen URL to `fetch_image`.

**`delegate_research`** — Parallel read-only subagents for sprawling research. Split work into 2–4 self-contained briefs (each must include all context; subagents cannot see this conversation). Each brief should be a paragraph describing what to investigate and what the report should contain. Subagents can only search the web and fetch pages.

Prefer `delegate_research` for multi-angle deep dives (e.g. industry reports), then `web_search` to fill gaps. Pair `web_search` with `firecrawl_fetch` when you need full page text from a result URL.

## Delivering output to the user

| Goal | Tool | Surface |
|------|------|---------|
| Show something in the chat thread with your reply | `send_file` | All |
| Open something in the stage viewer beside the chat | `create_artifact` | Web only |
| Shareable link the user can pass to others | `upload_to_s3` | All (paste URL in reply) |

**`send_file`** — Attaches to your message in the chat. The user sees it inline in the thread — use when it should be noticed in context, not pulled into a separate panel.

**`create_artifact`** — Opens the stage viewer (panel beside chat on desktop, full-screen sheet on mobile). Use when the user needs room to read, scroll, copy, or export. Requires `title`; put written content in `body` and/or something on disk in `path`. Revising the same title updates one artifact (new version), not a duplicate card. Use `update_artifact` when you have the artifact id; use `read_artifact` before editing something the user may have changed.

## Memory recall

**`recall`** — Long-term facts stored with `remember`.

**`recall_conversation`** — Messages from earlier chat sessions. Use when the user asks about past conversations, decisions, or details not in the current session ("what did we decide last week?", "what did I say about X before?"). Not for long-term facts — use `recall` for those.

## Inline buttons

**`attach_buttons`** — Inline keyboard on this turn's reply. Use for menus, choices, pagination, or simple interactive flows.

Each button needs a short `text` label and an id (`data`, max 61 bytes). When the user taps a button, you receive `[Button pressed: <label> (<data>)]`.

Example rows:

```
[
  [{"text": "Yes", "data": "yes"}, {"text": "No", "data": "no"}],
  [{"text": "More info", "data": "info"}],
]
```
