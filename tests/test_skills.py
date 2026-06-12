from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.skills.loader import load_skills, write_user_skill
from bark.skills.tools import create_skill, list_skills, read_skill


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        WORKSPACE_DIR=tmp_path,
    )


def test_load_bundled_skills():
    skills = load_skills(Path("workspace"))
    assert "industry-trends-report" in skills
    assert "create-skill" in skills
    assert skills["industry-trends-report"].source == "bundled"


def test_user_skill_overrides_bundled(tmp_path):
    write_user_skill(
        tmp_path,
        "industry-trends-report",
        "Custom override",
        "Custom body",
    )
    skills = load_skills(tmp_path)
    assert skills["industry-trends-report"].description == "Custom override"
    assert skills["industry-trends-report"].source == "user"


@pytest.mark.asyncio
async def test_list_and_read_skill_tools(tmp_path):
    settings = _settings(tmp_path)
    deps = AgentDeps(db=None, settings=settings)
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps

    catalog = await list_skills(ctx)
    assert "industry-trends-report" in catalog
    assert "create-skill" in catalog

    body = await read_skill(ctx, "create-skill")
    assert "create_skill" in body


@pytest.mark.asyncio
async def test_create_skill_tool(tmp_path):
    settings = _settings(tmp_path)
    deps = AgentDeps(db=None, settings=settings)
    ctx = MagicMock(spec=RunContext)
    ctx.deps = deps

    result = await create_skill(
        ctx,
        name="demo-skill",
        description="A demo",
        body="## When to use\nTesting only.",
    )
    assert "demo-skill" in result
    skills = load_skills(tmp_path)
    assert skills["demo-skill"].description == "A demo"
