"""GitHub integration tools."""

import asyncio

from github import Auth, Github
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps


def _github_client(settings):
    if not settings.github_token:
        return None
    return Github(auth=Auth.Token(settings.github_token))


async def search_github_issues(ctx: RunContext[AgentDeps], query: str) -> str:
    """Search GitHub issues (e.g. 'repo:owner/repo is:issue is:open')."""
    g = _github_client(ctx.deps.settings)
    if g is None:
        return "GitHub token is not configured."

    def _search():
        issues = g.search_issues(query=query)
        lines = []
        for issue in issues[:10]:
            assignee = issue.assignee.login if issue.assignee else "None"
            lines.append(
                f"- [{issue.state}] #{issue.number} {issue.title} "
                f"(Assignee: {assignee})\n  URL: {issue.html_url}"
            )
        g.close()
        return lines

    try:
        lines = await asyncio.to_thread(_search)
        if not lines:
            return f"No issues found for '{query}'."
        return f"Issues matching '{query}':\n" + "\n".join(lines)
    except Exception as exc:
        return f"GitHub search failed: {exc}"


async def _require_approval(ctx: RunContext[AgentDeps], description: str) -> bool:
    manager = ctx.deps.approval_manager
    chat_id = ctx.deps.chat_id
    if manager is None or chat_id is None:
        return False
    return await manager.request_approval(chat_id, description)


async def create_github_issue(
    ctx: RunContext[AgentDeps],
    repository: str,
    title: str,
    body: str,
    assignees: list[str] | None = None,
) -> str:
    """Create a GitHub issue. Requires approval."""
    approved = await _require_approval(
        ctx,
        f"Create GitHub issue in <b>{repository}</b>:\n<b>{title}</b>",
    )
    if not approved:
        return "Issue creation denied."

    g = _github_client(ctx.deps.settings)
    if g is None:
        return "GitHub token is not configured."

    def _create():
        repo = g.get_repo(repository)
        kwargs = {"title": title, "body": body}
        if assignees:
            kwargs["assignees"] = assignees
        issue = repo.create_issue(**kwargs)
        g.close()
        return issue

    try:
        issue = await asyncio.to_thread(_create)
        return f"Created issue #{issue.number}: {issue.title}\n{issue.html_url}"
    except Exception as exc:
        return f"Failed to create issue: {exc}"


async def create_github_pull_request(
    ctx: RunContext[AgentDeps],
    repository: str,
    title: str,
    body: str,
    head: str,
    base: str = "main",
) -> str:
    """Create a GitHub pull request. Requires approval."""
    approved = await _require_approval(
        ctx,
        f"Create PR in <b>{repository}</b>: {head} → {base}\n<b>{title}</b>",
    )
    if not approved:
        return "PR creation denied."

    g = _github_client(ctx.deps.settings)
    if g is None:
        return "GitHub token is not configured."

    def _create():
        repo = g.get_repo(repository)
        pr = repo.create_pull(title=title, body=body, head=head, base=base)
        g.close()
        return pr

    try:
        pr = await asyncio.to_thread(_create)
        return f"Created PR #{pr.number}: {pr.title}\n{pr.html_url}"
    except Exception as exc:
        return f"Failed to create PR: {exc}"
