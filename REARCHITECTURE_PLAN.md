# BarkPack → Bark Personal Assistant: Re-Architecture Plan

> **Audience:** This plan is written for AI coding agents to execute. Every phase has
> exact file paths, explicit tasks, acceptance criteria, and verification commands.
> Do NOT improvise architecture decisions — they are already made in this document.
> If something is genuinely blocked, stop and report; do not invent a workaround.

---

## 1. Context: What Exists Today

Source repo: `/Users/tsumacpro/BarkPack` (git repo, default branch work happens on `main`).

```
BarkPack/
├── bark-bot/          # Python 3.13 + uv + FastAPI "brain"
│   ├── main.py        # FastAPI app, mounts Slack/Web surfaces + admin APIs
│   ├── app/
│   │   ├── core/      # orchestrator.py (hand-rolled tool loop), llm.py (OpenRouter), context_compression.py
│   │   ├── agents/    # YAML "skills" synced to/from S3 via AgentLoader
│   │   ├── tools/     # ~57 BaseTool classes (Google Workspace, GitHub, Notion, Tavily, S3, sandbox coding, ...)
│   │   ├── surfaces/  # slack.py, web.py, cli.py
│   │   ├── memory/    # history.py, profile.py, vector_store.py (pgvector)
│   │   └── db/        # SQLAlchemy models incl. BetterAuth/OIDC/RBAC tables
│   └── (test_*.py debris in repo root)
├── bark-web/          # React 19 + TanStack Start dashboard (Biome, Tailwind 4, bun)
├── turbo.json, bun.lock, CONTRIBUTING-LLMS.md
```

### Known problems (verified in code, do not re-litigate)

**Speed:**
1. `app/tools/registry.py::get_all_available_tools` queries the `tools` table and
   **reconnects to every MCP server via stdio on every chat request**, and again on
   every MCP tool call (`MCPDynamicTool.run` opens a fresh stdio session each time).
2. `app/core/llm.py` logs the **entire request payload** (full message history) to the
   `api_logs` Postgres table before every LLM call, plus the full response after. It
   also `print()`s the full message JSON on every call.
3. `app/core/orchestrator.py` calls `compress_context()` before **every** loop
   iteration (token counting over full history each time).
4. No streaming anywhere — users wait for full completions.
5. Startup blocks on S3 skill sync + DB tool sync.
6. Default model is hardcoded (`z-ai/glm-5`) in a function signature.

**Architecture / best practice gaps:**
7. Hand-rolled agent loop with magic-string protocols (`__NO_REPLY__`,
   `__ATTACHMENT__|||path|||name`, `__LOAD_SKILL__:`) instead of typed tool results.
8. `exec()` of Python tool code stored in the DB (security hazard, unnecessary for personal use).
9. Enterprise IAM (OIDC, BetterAuth tables, RBAC roles, identity-map auth challenges)
   that is dead weight for a single-owner personal assistant.
10. No DB migrations (an `init_db.py` script), test scripts scattered in repo root,
    `mock_user` with admin role in the orchestrator.

---

## 2. Target: Bark, a Personal Assistant on Telegram

A single-owner personal assistant. Telegram is the **primary, full-featured surface**.
No web frontend in the critical path. No multi-tenant auth.

### Decisions (final — do not change)

| Concern | Decision | Rationale |
|---|---|---|
| Language/runtime | Python 3.13 + `uv` | Keep; team/tooling already set up |
| Agent framework | **Pydantic AI** (latest stable v1.x) | Type-safe tools, model-agnostic, native MCP client, streaming, dependency injection, Logfire observability. Replaces the entire hand-rolled orchestrator |
| LLM gateway | Keep **OpenRouter** (OpenAI-compatible) | Already configured; model set via env, never hardcoded |
| Telegram library | **aiogram 3.x** | Async-only, first-class FSM/middleware/filters, pairs with one asyncio loop |
| Ingestion mode | **Long polling** (not webhooks) | Personal bot: no public endpoint, no FastAPI, no signature verification needed. Simpler + deployable anywhere |
| Database | Keep **PostgreSQL + pgvector** (Railway) | Existing infra; simplified schema below |
| Object storage | Keep S3-compatible bucket, but only for artifact sharing | Drop S3 skill-sync entirely |
| Scheduler | **APScheduler** (`AsyncIOScheduler`) in the same event loop | Reminders, digests, proactive messages |
| Web dashboard | **Out of scope.** Archive `bark-web` | Telegram is the interface |
| Slack surface | **Out of scope.** Delete | Personal assistant, not workplace bot |
| Auth | Telegram user-ID allowlist (`OWNER_TELEGRAM_ID` + optional extra IDs) | Single owner |
| Dangerous actions | Human-in-the-loop via inline-keyboard approval | Replaces RBAC tool gating |

### Target repo layout

Create the new app as `bark/` inside the existing repo (keep git history; old code is
deleted in Phase 6, not before).

```
BarkPack/
├── bark/
│   ├── pyproject.toml            # uv project
│   ├── README.md
│   ├── AGENTS.md                 # instructions for AI agents working on this repo
│   ├── .env.example
│   ├── Dockerfile                # multi-stage, python:3.13-slim
│   ├── alembic/                  # migrations (alembic init)
│   ├── src/bark/
│   │   ├── __main__.py           # `python -m bark` → starts polling + scheduler
│   │   ├── config.py             # pydantic-settings, ALL env vars defined here
│   │   ├── agent/
│   │   │   ├── core.py           # the single Pydantic AI Agent definition
│   │   │   ├── prompts.py        # system prompt builder (persona + memory + datetime)
│   │   │   └── deps.py           # AgentDeps dataclass (db session, bot, chat_id, settings)
│   │   ├── tools/
│   │   │   ├── memory.py         # remember / recall / forget
│   │   │   ├── reminders.py      # schedule / list / cancel reminders
│   │   │   ├── web.py            # tavily search, firecrawl fetch
│   │   │   ├── google.py         # gmail read/draft/send, calendar, drive (ported)
│   │   │   ├── github.py         # issues, PRs (ported)
│   │   │   ├── notion.py         # search/read (ported)
│   │   │   ├── files.py          # send_file/send_photo to chat, S3 upload
│   │   │   ├── images.py         # image generation (ported)
│   │   │   └── shell.py          # sandboxed bash/python — requires approval
│   │   ├── telegram/
│   │   │   ├── bot.py            # Bot + Dispatcher wiring, middlewares
│   │   │   ├── handlers.py       # message/command/callback handlers
│   │   │   ├── streaming.py      # draft-message streaming (throttled edits)
│   │   │   ├── approval.py       # inline-keyboard approve/deny flow for gated tools
│   │   │   ├── voice.py          # voice note → text transcription
│   │   │   └── formatting.py     # markdown → Telegram HTML, message splitting
│   │   ├── memory/
│   │   │   ├── store.py          # message history persistence + retrieval
│   │   │   ├── compaction.py     # history summarization (only when over budget)
│   │   │   └── embeddings.py     # pgvector memory search
│   │   ├── scheduler.py          # APScheduler setup + job registry
│   │   └── db/
│   │       ├── models.py         # new slim schema
│   │       └── session.py
│   └── tests/
└── (legacy bark-bot/, bark-web/ — removed in Phase 6)
```

### Target DB schema (slim)

- `chats` — telegram_chat_id (PK), kind (private/group/topic), created_at
- `messages` — id, chat_id FK, role, content, tool_calls JSON, created_at (index on chat_id+created_at)
- `memories` — id, content, embedding vector(1536), source, created_at  *(replaces AgentPost + user profile)*
- `reminders` — id, chat_id, fire_at, recurrence (cron string nullable), payload, status
- `summaries` — id, chat_id, summary, through_message_id, created_at

**Deleted concepts:** `user`/`session`/`account`/`verification` (BetterAuth), `roles`,
`user_roles`, `surface_credentials`, `tools` (DB-stored tools), `api_logs`, `coding_tasks`.

---

## 3. Execution Phases

Each phase must end with: code compiles, listed verification commands pass, and a git
commit on a feature branch. **One phase per PR/commit-series. Do not mix phases.**

---

### Phase 0 — Scaffold (no behavior)

Branch: `rearch/phase-0-scaffold`

1. In `/Users/tsumacpro/BarkPack`, create `bark/` with the layout above (empty modules OK).
2. `cd bark && uv init --python 3.13`, then add dependencies:
   `uv add pydantic-ai aiogram apscheduler sqlalchemy[asyncio] asyncpg pgvector alembic pydantic-settings httpx logfire`
   and dev deps: `uv add --group dev pytest pytest-asyncio ruff`
3. Write `src/bark/config.py` using `pydantic-settings.BaseSettings`. Required vars:
   `TELEGRAM_BOT_TOKEN`, `OWNER_TELEGRAM_ID`, `ALLOWED_TELEGRAM_IDS` (csv, optional),
   `OPENROUTER_API_KEY`, `PRIMARY_MODEL` (default: check OpenRouter rankings and pick the
   current best mid-tier model; never hardcode in code paths), `FAST_MODEL` (for
   summaries/routing), `DATABASE_URL`, `S3_*` (optional), `TAVILY_API_KEY` (optional),
   `LOGFIRE_TOKEN` (optional). Mirror all of them in `.env.example` with comments.
4. Write `AGENTS.md` (see Section 4 — copy it verbatim).
5. Configure `ruff` (line-length 100) in `pyproject.toml`; add `pytest` asyncio_mode=auto.

**Acceptance:** `uv run python -c "from bark.config import Settings"` works;
`uv run ruff check .` passes; repo-root turbo/bun files untouched.

---

### Phase 1 — Agent core (Pydantic AI replaces the orchestrator)

Branch: `rearch/phase-1-agent-core`

1. `src/bark/agent/deps.py`: define `@dataclass AgentDeps` holding `db: AsyncSession`,
   `bot: Bot | None`, `chat_id: int | None`, `settings: Settings`.
2. `src/bark/agent/core.py`: define ONE `Agent` instance:
   - Model: `OpenAIChatModel` (or current pydantic-ai equivalent) pointed at
     `https://openrouter.ai/api/v1` with `settings.PRIMARY_MODEL`.
   - `deps_type=AgentDeps`, `retries=2`.
   - System prompt via `@agent.instructions` decorated function in `prompts.py`:
     persona ("Bark, a sharp personal assistant"), current datetime, owner name, and the
     top-k relevant `memories` (injected, see Phase 3). **No `__NO_REPLY__` protocol** —
     in group chats, the relevance decision happens in the Telegram handler (Phase 2),
     not via a magic sentinel.
   - **Usage limits** (pydantic-ai `UsageLimits`): request_limit ~25 per run (replaces
     MAX_ITERATIONS=100).
3. Register two starter tools with `@agent.tool` (plain async functions, typed args,
   typed returns — NOT classes): `get_current_time`, `web_search` (Tavily, skip
   gracefully if no key).
4. CLI smoke entrypoint: `uv run python -m bark.agent.core "what time is it"` runs the
   agent once with stub deps and prints output + usage.
5. Wire Logfire instrumentation behind `if settings.LOGFIRE_TOKEN` (`logfire.configure()`
   + `logfire.instrument_pydantic_ai()`). NO print-debugging of payloads anywhere.

**Acceptance:** CLI smoke test returns a sensible answer using a real OpenRouter call;
tool calling works (`web_search` invoked for a query that needs it); ruff clean.

---

### Phase 2 — Telegram surface (full-featured)

Branch: `rearch/phase-2-telegram`

1. `telegram/bot.py`: aiogram 3 `Bot` + `Dispatcher`, long polling. Middlewares:
   - **Auth middleware**: drop updates from users not in allowlist (log once, don't reply).
   - **DB session middleware**: inject `AsyncSession` per update.
2. `telegram/handlers.py`:
   - `/start`, `/help` — static replies.
   - `/new` — start a fresh conversation thread (archives current history pointer).
   - `/model` — show/set `PRIMARY_MODEL` override at runtime (inline keyboard of 3–4 presets).
   - `/remind` quick syntax passthrough to the reminder tool.
   - Default message handler: text, photos (pass as image input to the model — pydantic-ai
     supports multimodal input), documents (download to tmp, give the agent the path),
     voice (route through `voice.py`).
   - In **group chats**: respond only when mentioned, replied-to, or when a lightweight
     `FAST_MODEL` relevance check says the message is addressed to the bot.
3. `telegram/streaming.py` — the key UX feature:
   - On message receipt: `bot.send_chat_action(chat_id, "typing")`, then send a draft
     message ("…"), then consume `agent.run_stream()` and `edit_message_text` the draft,
     **throttled to one edit per ~1.0s** and only when content changed (Telegram
     rate limits; back off on `TelegramRetryAfter`).
   - When a tool is being called, set the draft to a status line (e.g. `🔍 searching the web…`)
     — this replaces the old Slack emoji-reaction system.
   - Final message rendered via `formatting.py`: convert model markdown → Telegram HTML
     (parse_mode=HTML), split messages over 4096 chars on paragraph boundaries.
4. `telegram/approval.py`:
   - Implement a pydantic-ai **deferred/approval-required tool** wrapper: gated tools
     (`send_gmail`, `shell.*`, anything destructive) emit an inline keyboard
     [✅ Approve] [❌ Deny] and suspend; the callback handler resumes the run with the
     decision. Use aiogram FSM or an in-memory `dict[approval_id, Future]` with a 10-min timeout.
5. `telegram/voice.py`: download voice note → transcribe via an STT endpoint available
   through the configured providers (env `STT_MODEL`); feed transcript to the agent;
   prefix the reply with the transcript quote.
6. File outputs: tools return a typed `SendFile(path, caption)` result; the handler sends
   via `bot.send_document`/`send_photo`. **Delete the `__ATTACHMENT__|||` protocol.**

**Acceptance:** Manual test against a real bot token: text chat streams token-by-token
via edits; a photo question works; an approval-gated dummy tool shows buttons and
resumes correctly; non-allowlisted account gets silence.

---

### Phase 3 — Memory & persistence

Branch: `rearch/phase-3-memory`

1. `db/models.py` + alembic migration `0001_initial` creating the slim schema from
   Section 2 (enable `CREATE EXTENSION IF NOT EXISTS vector` in the migration).
2. `memory/store.py`: persist every user/assistant message (and compact tool-call
   summaries, NOT full payloads). Load history for a chat as pydantic-ai message
   history. History budget: last N messages ≤ `HISTORY_TOKEN_BUDGET` (env, default 24k).
3. `memory/compaction.py`: ONLY when the budget is exceeded, summarize the overflow with
   `FAST_MODEL` into `summaries` and prepend the latest summary to context.
   **Never run compaction pre-emptively on every call** (this was problem #3).
4. `memory/embeddings.py`: embed `memories.content` on write (OpenRouter embedding model,
   env `EMBEDDING_MODEL`); cosine search top-5 for prompt injection.
5. `tools/memory.py`: `remember(fact)`, `recall(query)`, `forget(memory_id)` agent tools.
6. Add `instructions` injection: top-5 relevant memories for the incoming message.

**Acceptance:** `uv run alembic upgrade head` works on a fresh DB; telling the bot
"remember I'm allergic to peanuts" then asking "what am I allergic to?" in a **new**
conversation works; a 100-message conversation triggers exactly one compaction.

---

### Phase 4 — Tool migration (port the valuable 20%, delete the rest)

Branch: `rearch/phase-4-tools`

Port from `bark-bot/app/tools/` to `bark/src/bark/tools/`, converting each `BaseTool`
class to a typed `@agent.tool` function. Port ONLY:

| New module | Port from | Tools | Gated? |
|---|---|---|---|
| `web.py` | knowledge_tools.py | tavily_search, firecrawl_fetch | no |
| `google.py` | google_workspace_tools.py | gmail read/draft, calendar create/freebusy, drive search, docs read/create, sheets read/update | `send_gmail` gated |
| `github.py` | github_tools.py | search issues, create issue, create PR | create_* gated |
| `notion.py` | knowledge_tools.py | search_notion, read_notion_page | no |
| `images.py` | image_tools.py | generate_image (returns SendFile) | no |
| `files.py` | s3_tools.py + attachment_tools.py | upload_to_s3, send_file | no |
| `shell.py` | execution_tools.py | run_bash, run_python (local subprocess with timeout+cwd jail) | **always gated** |
| `reminders.py` | (new) | schedule_reminder, list_reminders, cancel_reminder | no |

**Do NOT port:** railway_tools, slack_tools, news_tools, pdf_tools, the 17 Daytona
sandbox coding tools, load_skill/skill_tools, summarization_tools, DB-stored Python
tools (`exec()` — delete the concept), per-request MCP discovery.

**MCP, done right:** add optional MCP servers via pydantic-ai's native MCP client
(`MCPServerStdio`), configured in `config.py` from a `mcp.json`-style env/file, with
**connections opened once at startup and reused** (problem #1 fixed by construction).

**Acceptance:** each ported tool has a unit test with mocked HTTP; gated tools verified
to require approval; `uv run pytest` green.

---

### Phase 5 — Proactive features (scheduler)

Branch: `rearch/phase-5-scheduler`

1. `scheduler.py`: `AsyncIOScheduler` started alongside polling in `__main__.py`.
   Jobs persisted via the `reminders` table (reload on boot; APScheduler jobstore in
   memory, table is source of truth).
2. Reminder firing → message to the owner's chat; recurring reminders via cron strings.
3. Optional morning digest job (env `DIGEST_CRON`, off by default): agent runs a canned
   prompt ("summarize my calendar + unread important email") and sends the result.

**Acceptance:** "remind me in 2 minutes to stretch" fires a message in ~2 minutes;
reminders survive a process restart.

---

### Phase 6 — Cutover, deletion, deployment

Branch: `rearch/phase-6-cutover`

1. Deployment: single `Dockerfile` (multi-stage, `python:3.13-slim`, `uv sync --frozen`),
   `CMD ["python", "-m", "bark"]`. Railway service: just env vars + Postgres attachment.
   No public networking needed (long polling).
2. Delete `bark-web/`, `bark-bot/`, `turbo.json`, `bun.lock`, `bunfig.toml`, root
   `package.json`, `slack_manifest.yaml`, and the stray `test_*.py` files. Move anything
   of historical value into `docs/legacy/` first (README architecture notes).
3. Rewrite root `README.md` for the new project; update/replace `CONTRIBUTING-LLMS.md`
   with a pointer to `bark/AGENTS.md`.
4. Final pass: confirm zero references to Slack, OIDC, BetterAuth, RBAC, S3 skill sync,
   `__NO_REPLY__`, `__ATTACHMENT__`, `__LOAD_SKILL__`.

**Acceptance:** fresh clone + `.env` + `docker compose up` (Postgres) + `uv run python -m bark`
gives a working assistant; `rg "__NO_REPLY__|__ATTACHMENT__|BetterAuth|OIDC" --iglob '!docs/legacy/**'`
returns nothing.

---

## 4. AGENTS.md (copy verbatim into `bark/AGENTS.md` in Phase 0)

```markdown
# Working on Bark — Rules for AI Agents

## What this is
Bark is a single-owner personal assistant. One Pydantic AI agent, one Telegram bot
(aiogram 3, long polling), Postgres + pgvector for memory, APScheduler for reminders.

## Hard rules
1. Use `uv` for everything: `uv run pytest`, `uv add <pkg>`. Never pip.
2. Tools are typed async functions decorated with `@agent.tool`. Never create tool
   classes, registries, or magic-string return protocols. Tools return typed values.
3. Never log or print full LLM payloads. Observability goes through Logfire only.
4. Anything destructive (sending email, shell commands, creating PRs) must go through
   the approval flow in `telegram/approval.py`. Never bypass it.
5. All config comes from `config.py` (pydantic-settings). Never read `os.getenv`
   elsewhere; never hardcode model names, chat IDs, or tokens.
6. Schema changes require an alembic migration. Never edit applied migrations.
7. Telegram output: HTML parse mode via `formatting.py`; respect the 4096-char split
   and the 1-edit-per-second streaming throttle. Catch `TelegramRetryAfter`.
8. Keep it single-agent. Do not add multi-agent orchestration, handoffs, or skill
   loading unless explicitly asked.

## Verify before you finish
- `uv run ruff check . && uv run pytest`
- If you touched the agent or tools: run the CLI smoke test
  `uv run python -m bark.agent.core "smoke test"`.
```

---

## 5. Why this is faster than today (traceability)

| Today's bottleneck | Fix in plan |
|---|---|
| MCP stdio reconnect per request AND per tool call | Persistent MCP sessions at startup (Phase 4) |
| Full request/response payloads written to `api_logs` every LLM call | Table deleted; Logfire tracing instead (Phases 1, 3) |
| `compress_context` token-counts full history before every iteration | Compaction only on budget overflow (Phase 3) |
| No streaming; users wait for full completion | `run_stream` + throttled message edits (Phase 2) |
| DB tool-table fetch + dynamic compile per request | Static typed tools imported at startup (Phase 4) |
| Startup S3 skill sync + DB tool sync | Both concepts deleted (Phases 4, 6) |
| Up-to-100-iteration loop with forced summary call | `UsageLimits(request_limit=25)` (Phase 1) |
| FastAPI + webhook + signature verification hop (Slack) | Long polling, zero inbound HTTP (Phase 2) |
```
