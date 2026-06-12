"""Load bundled and user-defined skills."""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)
_FIELD_RE = re.compile(r"^(\w+):\s*(.+)$", re.MULTILINE)


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    body: str
    source: str  # "bundled" or "user"


def _parse_frontmatter(text: str, fallback_name: str) -> tuple[str, str, str]:
    match = _FRONTMATTER_RE.match(text.strip())
    if not match:
        return fallback_name, "", text.strip()

    fields = dict(_FIELD_RE.findall(match.group(1)))
    name = fields.get("name", fallback_name).strip()
    description = fields.get("description", "").strip()
    body = match.group(2).strip()
    return name, description, body


def _skill_from_text(text: str, fallback_name: str, source: str) -> Skill:
    name, description, body = _parse_frontmatter(text, fallback_name=fallback_name)
    if not description and body:
        first_line = body.split("\n", 1)[0].strip().lstrip("#").strip()
        description = first_line[:200]
    return Skill(name=name, description=description, body=body, source=source)


def _read_skill_file(path: Path, source: str) -> Skill | None:
    if not path.is_file() or path.suffix.lower() != ".md":
        return None
    text = path.read_text(encoding="utf-8")
    return _skill_from_text(text, fallback_name=path.stem, source=source)


def _load_bundled_skills() -> dict[str, Skill]:
    skills: dict[str, Skill] = {}
    bundled = resources.files("bark.skills") / "bundled"
    if not bundled.is_dir():
        return skills
    for entry in bundled.iterdir():
        if not entry.name.endswith(".md"):
            continue
        text = entry.read_text(encoding="utf-8")
        skill = _skill_from_text(text, fallback_name=Path(entry.name).stem, source="bundled")
        skills[skill.name] = skill
    return skills


def _user_skills_dir(workspace_dir: Path) -> Path:
    return workspace_dir / "skills"


def load_skills(workspace_dir: Path) -> dict[str, Skill]:
    """Return skills keyed by name. User skills override bundled names."""
    skills = _load_bundled_skills()

    user_dir = _user_skills_dir(workspace_dir)
    if user_dir.is_dir():
        for path in sorted(user_dir.glob("*.md")):
            skill = _read_skill_file(path, source="user")
            if skill:
                skills[skill.name] = skill

    return skills


def format_skill_catalog(skills: dict[str, Skill]) -> str:
    if not skills:
        return ""
    lines = [
        "Available skills (call read_skill with the skill name before following one):",
    ]
    for name in sorted(skills):
        skill = skills[name]
        tag = "user" if skill.source == "user" else "default"
        lines.append(f"- {name} ({tag}): {skill.description}")
    lines.append("Use create_skill to add reusable workflows under workspace/skills/.")
    return "\n".join(lines)


def render_skill(skill: Skill) -> str:
    return f"# Skill: {skill.name}\n\n{skill.description}\n\n---\n\n{skill.body}"


def write_user_skill(workspace_dir: Path, name: str, description: str, body: str) -> Path:
    safe_name = re.sub(r"[^\w.-]+", "-", name.strip()).strip("-") or "skill"
    user_dir = _user_skills_dir(workspace_dir)
    user_dir.mkdir(parents=True, exist_ok=True)
    path = user_dir / f"{safe_name}.md"
    content = f"---\nname: {safe_name}\ndescription: {description.strip()}\n---\n\n{body.strip()}\n"
    path.write_text(content, encoding="utf-8")
    return path
