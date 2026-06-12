# Working on Bark — Rules for AI Agents

## What this is
Bark is a single-owner personal assistant. One Pydantic AI agent, one Telegram bot
(aiogram 3, long polling), Postgres + pgvector for memory, APScheduler for reminders.

## Hard rules
1. Use `uv` for everything: `uv run pytest`, `uv add <pkg>`. Never pip.
2. Tools are typed async functions decorated with `@agent.tool`. Never create tool
   classes, registries, or magic-string return protocols. Tools return typed values.
3. Never log or print full LLM payloads. Observability goes through Logfire only.
4. Anything destructive (sending email, creating PRs) must go through the approval
   flow in `telegram/approval.py`. Never bypass it. Shell/python execution is not
   gated; treat the workspace as trusted for the owner.
5. All config comes from `config.py` (pydantic-settings). Never read `os.getenv`
   elsewhere; never hardcode model names, chat IDs, or tokens.
6. Schema changes require an alembic migration. Never edit applied migrations.
7. Telegram output: HTML parse mode via `formatting.py`; respect the 4096-char split
   and the 1-edit-per-second streaming throttle. Catch `TelegramRetryAfter`.
8. Keep it single-agent with one bounded exception: the main agent may fan out
   read-only research subagents via `delegate_research` in `tools/subagents.py`.
   Subagents are fresh agents on `SUBAGENT_MODEL` with web tools only — no DB,
   no Telegram, no approval-gated tools, no nesting, no handoffs. Reusable
   workflows live in `skills/` (bundled defaults + `workspace/skills/` user files);
   use `list_skills`, `read_skill`, and `create_skill` — do not add orchestration
   or agent-to-agent routing beyond this.

## Verify before you finish
- `uv run ruff check . && uv run pytest`
- If you touched the agent or tools: run the CLI smoke test
  `uv run python -m bark.agent.core "smoke test"`.
