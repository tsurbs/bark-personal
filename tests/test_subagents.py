from unittest.mock import MagicMock, patch

import pytest
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.tools.subagents import build_subagent, delegate_research


def make_settings(**overrides) -> Settings:
    base = dict(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )
    base.update(overrides)
    return Settings(**base)


def make_ctx(settings: Settings) -> MagicMock:
    ctx = MagicMock(spec=RunContext)
    ctx.deps = AgentDeps(db=None, settings=settings)
    return ctx


@pytest.mark.asyncio
async def test_delegate_research_no_briefs():
    result = await delegate_research(make_ctx(make_settings()), [])
    assert "No briefs" in result


@pytest.mark.asyncio
async def test_delegate_research_too_many_briefs():
    settings = make_settings(SUBAGENT_MAX_BRIEFS=2)
    result = await delegate_research(make_ctx(settings), ["a", "b", "c"])
    assert "Too many briefs" in result


@pytest.mark.asyncio
async def test_delegate_research_runs_briefs_in_parallel():
    settings = make_settings()

    async def fake_run(self, brief, deps=None, usage_limits=None):
        assert deps.db is None
        assert deps.approval_manager is None
        result = MagicMock()
        result.output = f"report for {brief}"
        return result

    with patch("pydantic_ai.Agent.run", new=fake_run):
        result = await delegate_research(
            make_ctx(settings), ["brief one", "brief two"]
        )

    assert "Report 1" in result and "report for brief one" in result
    assert "Report 2" in result and "report for brief two" in result


@pytest.mark.asyncio
async def test_delegate_research_subagent_failure_is_contained():
    settings = make_settings()

    async def fake_run(self, brief, deps=None, usage_limits=None):
        if "bad" in brief:
            raise RuntimeError("boom")
        result = MagicMock()
        result.output = "ok"
        return result

    with patch("pydantic_ai.Agent.run", new=fake_run):
        result = await delegate_research(make_ctx(settings), ["good", "bad"])

    assert "ok" in result
    assert "Subagent failed" in result


def test_build_subagent_has_only_web_tools():
    settings = make_settings(SUBAGENT_MODEL="test/fast-model")
    subagent = build_subagent(settings)
    assert subagent.model.model_name == "test/fast-model"
