"""Terminal approval prompts for destructive tools."""

from __future__ import annotations

import asyncio
import re

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt

from bark.approval.protocol import APPROVAL_TIMEOUT_SECONDS


def _strip_html(text: str) -> str:
    return re.sub(r"</?[^>]+>", "", text)


class CliApprovalManager:
    """Prompts on stdin for tool approvals (feature-parity with Telegram keyboards)."""

    def __init__(self, console: Console, *, auto_approve: bool = False) -> None:
        self.console = console
        self.auto_approve = auto_approve

    async def request_approval(self, chat_id: int, description: str) -> bool:
        del chat_id
        plain = _strip_html(description)
        if self.auto_approve:
            self.console.print("[dim]auto-approved[/dim]", plain.splitlines()[0])
            return True

        self.console.print()
        self.console.print(
            Panel(
                plain,
                title="[bold yellow]Approval required[/bold yellow]",
                border_style="yellow",
            )
        )

        loop = asyncio.get_running_loop()
        try:
            answer = await asyncio.wait_for(
                loop.run_in_executor(
                    None,
                    lambda: Prompt.ask(
                        "[bold]Approve?[/bold]",
                        choices=["y", "n", "yes", "no"],
                        default="n",
                        show_choices=False,
                    ),
                ),
                timeout=APPROVAL_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            self.console.print("[red]Approval timed out. Action cancelled.[/red]")
            return False

        approved = answer.lower() in {"y", "yes"}
        self.console.print(
            "[green]Approved.[/green]" if approved else "[red]Denied.[/red]"
        )
        return approved

    async def resolve(self, approval_id: str, approved: bool) -> bool:
        del approval_id, approved
        return False
