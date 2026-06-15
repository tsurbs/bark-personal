"""Pydantic AI agent definition."""

from __future__ import annotations

import asyncio
import logging
import sys
from datetime import UTC, datetime

from pydantic_ai import Agent, RunContext
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openrouter import OpenRouterProvider

from bark.agent.deps import AgentDeps
from bark.agent.prompts import dynamic_instructions
from bark.config import Settings, get_settings
from bark.skills import tools as skill_tools
from bark.tools import browser as browser_tools
from bark.tools import files as file_tools
from bark.tools import github_tools, google_tools, memory_tools, notion_tools
from bark.tools import images as image_tools
from bark.tools import reminders as reminder_tools
from bark.tools import shell as shell_tools
from bark.tools import subagents as subagent_tools
from bark.tools import threads as thread_tools
from bark.tools import ui as ui_tools
from bark.tools import web as web_tools
from bark.tools import web_images as web_image_tools

logger = logging.getLogger(__name__)

def _configure_logfire(settings: Settings) -> None:
    if not settings.logfire_token:
        return
    try:
        import logfire

        logfire.configure(token=settings.logfire_token)
        logfire.instrument_pydantic_ai()
    except Exception:
        logger.warning("Logfire configuration failed", exc_info=True)


def build_model(settings: Settings, model_name: str | None = None) -> OpenAIChatModel:
    name = model_name or settings.primary_model
    provider = OpenRouterProvider(api_key=settings.openrouter_api_key)
    return OpenAIChatModel(name, provider=provider)


def create_agent(
    settings: Settings,
    model_name: str | None = None,
    extra_toolsets: list | None = None,
) -> Agent[AgentDeps, str]:
    _configure_logfire(settings)
    agent: Agent[AgentDeps, str] = Agent(
        build_model(settings, model_name),
        deps_type=AgentDeps,
        retries=2,
        toolsets=extra_toolsets or [],
    )

    agent.instructions(dynamic_instructions)

    @agent.tool
    async def get_current_time(ctx: RunContext[AgentDeps]) -> str:
        """Return the current UTC date and time."""
        return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    agent.tool(web_tools.web_search)
    agent.tool(web_tools.firecrawl_fetch)
    agent.tool(web_image_tools.search_images)
    agent.tool(web_image_tools.fetch_image)
    agent.tool(web_image_tools.firecrawl_page_images)
    agent.tool(subagent_tools.delegate_research)
    agent.tool(memory_tools.remember)
    agent.tool(memory_tools.recall)
    agent.tool(memory_tools.recall_conversation)
    agent.tool(memory_tools.forget)
    agent.tool(thread_tools.merge_threads)
    agent.tool(reminder_tools.schedule_reminder)
    agent.tool(reminder_tools.list_reminders)
    agent.tool(reminder_tools.cancel_reminder)
    agent.tool(github_tools.search_github_issues)
    agent.tool(github_tools.create_github_issue)
    agent.tool(github_tools.create_github_pull_request)
    agent.tool(notion_tools.search_notion)
    agent.tool(notion_tools.read_notion_page)
    agent.tool(image_tools.generate_image)
    agent.tool(file_tools.send_file)
    agent.tool(ui_tools.attach_buttons)
    agent.tool(file_tools.list_files)
    agent.tool(file_tools.upload_to_s3)
    agent.tool(shell_tools.run_bash)
    agent.tool(shell_tools.run_python)
    agent.tool(skill_tools.list_skills)
    agent.tool(skill_tools.read_skill)
    agent.tool(skill_tools.create_skill)
    agent.tool(google_tools.read_gmail_messages)
    agent.tool(google_tools.read_gmail_message)
    agent.tool(google_tools.draft_gmail)
    agent.tool(google_tools.draft_gmail_reply)
    agent.tool(google_tools.send_gmail)
    agent.tool(google_tools.send_gmail_reply)
    agent.tool(google_tools.modify_gmail_labels)
    agent.tool(google_tools.trash_gmail_message)
    agent.tool(google_tools.create_calendar_event)
    agent.tool(google_tools.list_calendar_events)
    agent.tool(google_tools.get_calendar_event)
    agent.tool(google_tools.update_calendar_event)
    agent.tool(google_tools.delete_calendar_event)
    agent.tool(google_tools.find_calendar_freebusy)
    agent.tool(google_tools.search_drive_files)
    agent.tool(google_tools.read_drive_file)
    agent.tool(google_tools.create_drive_folder)
    agent.tool(google_tools.upload_drive_file)
    agent.tool(google_tools.rename_drive_file)
    agent.tool(google_tools.move_drive_file)
    agent.tool(google_tools.share_drive_file)
    agent.tool(google_tools.delete_drive_file)
    agent.tool(google_tools.read_google_doc)
    agent.tool(google_tools.create_google_doc)
    agent.tool(google_tools.create_google_doc_with_content)
    agent.tool(google_tools.append_google_doc)
    agent.tool(google_tools.insert_text_into_google_doc)
    agent.tool(google_tools.replace_text_in_google_doc)
    agent.tool(google_tools.delete_text_in_google_doc)
    agent.tool(google_tools.rename_google_doc)
    agent.tool(google_tools.read_google_sheet)
    agent.tool(google_tools.get_google_sheet_info)
    agent.tool(google_tools.create_google_sheet)
    agent.tool(google_tools.update_google_sheet)
    agent.tool(google_tools.append_google_sheet_rows)
    agent.tool(google_tools.clear_google_sheet_range)

    async def _only_when_browsing(ctx: RunContext[AgentDeps], tool_def):
        settings = ctx.deps.settings
        if browser_tools.has_browser_session(
            ctx.deps.chat_id,
            settings.browser_idle_timeout_seconds,
        ):
            return tool_def
        return None

    agent.tool(browser_tools.open_browser)
    agent.tool(browser_tools.close_browser, prepare=_only_when_browsing)
    agent.tool(browser_tools.browser_navigate, prepare=_only_when_browsing)
    agent.tool(browser_tools.browser_snapshot, prepare=_only_when_browsing)
    agent.tool(browser_tools.browser_click, prepare=_only_when_browsing)
    agent.tool(browser_tools.browser_type, prepare=_only_when_browsing)
    agent.tool(browser_tools.browser_screenshot, prepare=_only_when_browsing)

    return agent


async def run_cli(prompt: str) -> None:
    """Deprecated smoke test — use `bark-cli ask` for full feature parity."""
    from rich.console import Console

    from bark.cli.session import CliSession

    settings = get_settings()
    _configure_logfire(settings)
    session = CliSession(settings=settings, console=Console(), chat_id=settings.owner_telegram_id)
    await session.startup(with_scheduler=False)
    try:
        await session.run_turn(prompt)
    finally:
        await session.shutdown()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    prompt = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "what time is it?"
    asyncio.run(run_cli(prompt))


if __name__ == "__main__":
    main()
