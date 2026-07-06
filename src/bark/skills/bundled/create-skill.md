---
name: create-skill
description: Author a new reusable Bark skill and save it under workspace/skills/.
---

Use this skill when the user wants to define a new reusable workflow, playbook, or "skill" for Bark.

## What a skill is

A skill is a markdown file with YAML frontmatter (`name`, `description`) and a body that describes when to use the workflow and step-by-step instructions. Skills live in:

- **Default (bundled):** shipped with Bark — do not edit these in place.
- **User:** `workspace/skills/*.md` — created with `create_skill` or `run_python`.

After saving, the skill appears in `list_skills` and can be loaded with `read_skill`.

## Authoring checklist

1. **Name** — short, kebab-case (e.g. `weekly-standup-prep`).
2. **Description** — one line: what it does and when to use it.
3. **Body** must include:
   - **When to use** — triggers / user phrases.
   - **Workflow** — numbered steps naming specific tools (`web_search`, `delegate_research`, `run_python`, `send_file`, etc.).
   - **Deliverable** — what the user receives in chat vs in the stage viewer or as a file.
   - **Pitfalls** — limits (timeouts, encoding, approval on destructive tools).

Keep skills focused: one job per skill. Prefer referencing existing tools over inventing new ones.

## How to save

Call `create_skill` with:

- `name` — skill id (kebab-case)
- `description` — catalog line shown in `list_skills`
- `body` — markdown instructions (no frontmatter in the body; `create_skill` adds it)

Example:

```
create_skill(
  name="competitor-scan",
  description="Quick competitive landscape from web research.",
  body="## When to use\\n...\\n## Workflow\\n1. web_search ...",
)
```

Confirm the path returned, then `read_skill` to verify. Tell the user they can invoke it by name in future chats.

## Updating skills

`create_skill` overwrites an existing user skill with the same name. To retire a skill, delete its file from `workspace/skills/` with `run_bash` (e.g. `rm workspace/skills/old-skill.md`).
