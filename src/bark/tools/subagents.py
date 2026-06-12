"""Bounded research subagents (Cursor-style explore agents).

One tool, `delegate_research`, lets the main agent fan out independent
research briefs to fresh, read-only subagents that run in parallel on a
cheap model and return text reports. Subagents have no DB, no Telegram,
no approval-gated tools — they can only search and read the web — so the
single-agent architecture and the approval flow are preserved.
"""

from __future__ import annotations

import asyncio
import logging

from pydantic_ai import Agent, RunContext
from pydantic_ai.usage import UsageLimits

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.tools import web as web_tools

logger = logging.getLogger(__name__)

_SUBAGENT_INSTRUCTIONS = (
    "You are a focused research subagent for a personal assistant. You receive "
    "one self-contained research brief. Investigate it using web search and page "
    "fetches, then return a single, dense, well-organized report in plain text: "
    "key findings first, supporting details and source URLs after. Do not ask "
    "questions back — the brief is all the context you will get. If the brief "
    "cannot be answered, say what you found and what is missing."
)


def build_subagent(settings: Settings) -> Agent[AgentDeps, str]:
    """Create a fresh read-only research agent on the configured subagent model."""
    from bark.agent.core import build_model

    subagent: Agent[AgentDeps, str] = Agent(
        build_model(settings, settings.subagent_model),
        deps_type=AgentDeps,
        retries=2,
        instructions=_SUBAGENT_INSTRUCTIONS,
    )
    subagent.tool(web_tools.web_search)
    subagent.tool(web_tools.firecrawl_fetch)
    return subagent


async def _run_one(
    settings: Settings,
    brief: str,
    semaphore: asyncio.Semaphore,
) -> str:
    # Fresh deps: no DB, bot, or approval manager — read-only by construction.
    deps = AgentDeps(db=None, settings=settings)
    limits = UsageLimits(request_limit=settings.subagent_request_limit)
    async with semaphore:
        try:
            subagent = build_subagent(settings)
            result = await subagent.run(brief, deps=deps, usage_limits=limits)
            return result.output
        except Exception as exc:
            logger.warning("Research subagent failed", exc_info=True)
            return f"Subagent failed: {exc}"


async def delegate_research(ctx: RunContext[AgentDeps], briefs: list[str]) -> str:
    """Delegate independent research briefs to parallel read-only subagents.

    Use this for sprawling research or evaluation tasks: split the work into
    self-contained briefs (each must include all context needed, since
    subagents cannot see this conversation), and you will get back one report
    per brief. Subagents can only search the web and fetch pages; they cannot
    use memory, files, email, or any other tools. Prefer 2-4 briefs; each
    brief should be a paragraph describing what to investigate and what the
    report should contain.
    """
    settings = ctx.deps.settings
    if not briefs:
        return "No briefs provided."
    if len(briefs) > settings.subagent_max_briefs:
        return (
            f"Too many briefs ({len(briefs)}); the limit is "
            f"{settings.subagent_max_briefs}. Merge or drop some briefs."
        )
    semaphore = asyncio.Semaphore(settings.subagent_max_parallel)
    reports = await asyncio.gather(
        *(_run_one(settings, brief, semaphore) for brief in briefs)
    )
    sections = [
        f"## Report {i} — brief: {brief[:120]}\n\n{report}"
        for i, (brief, report) in enumerate(zip(briefs, reports, strict=True), start=1)
    ]
    return "\n\n".join(sections)
