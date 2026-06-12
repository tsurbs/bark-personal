"""Skill discovery and authoring tools."""

from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.skills.loader import format_skill_catalog, load_skills, render_skill, write_user_skill


async def list_skills(ctx: RunContext[AgentDeps]) -> str:
    """List available skills (default and user-defined reusable workflows)."""
    skills = load_skills(ctx.deps.settings.workspace_dir)
    return format_skill_catalog(skills) or "No skills are configured yet."


async def read_skill(ctx: RunContext[AgentDeps], name: str) -> str:
    """Load the full instructions for a skill by name."""
    skills = load_skills(ctx.deps.settings.workspace_dir)
    skill = skills.get(name.strip())
    if skill is None:
        known = ", ".join(sorted(skills)) or "(none)"
        return f"Unknown skill '{name}'. Known skills: {known}"
    return render_skill(skill)


async def create_skill(
    ctx: RunContext[AgentDeps],
    name: str,
    description: str,
    body: str,
) -> str:
    """Create or overwrite a user skill markdown file under workspace/skills/."""
    path = write_user_skill(ctx.deps.settings.workspace_dir, name, description, body)
    return f"Saved skill '{name}' to {path}."
