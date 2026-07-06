"""Rich terminal rendering for streamed agent replies."""

from __future__ import annotations

import shutil
from pathlib import Path

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from bark.conversation.llm_debug import TurnLlmDebugTracker
from bark.conversation.timing import TurnTimer
from bark.conversation.tokens import TurnTokenTracker
from bark.tools.types import SendFile


class CliStreamRenderer:
    """CLI reply renderer — tool status lines while running, one panel at end.

    Rich Live cannot reliably redraw in-place in some terminals (e.g. Cursor's
    integrated terminal), so we avoid it and print the assistant reply once.
    """

    def __init__(self, console: Console) -> None:
        self.console = console

    def start(self) -> None:
        return

    def stop(self) -> None:
        return

    async def on_status(self, status: str) -> None:
        self.console.print(f"[dim italic]{status}[/dim italic]")

    async def on_text(self, text: str) -> None:
        return

    def finish(self, text: str) -> None:
        self.console.print(Panel(Markdown(text), title="Bark", border_style="blue"))


def render_tokens(console: Console, tracker: TurnTokenTracker) -> None:
    """Print prompt estimates and provider-reported API token usage."""
    table = Table(title="Turn tokens", title_style="dim", border_style="dim")
    table.add_column("Step")
    table.add_column("In", justify="right", style="cyan")
    table.add_column("Out", justify="right", style="cyan")
    table.add_column("Origin", style="dim")

    estimate_rows = tracker.estimate_rows()
    if estimate_rows:
        for line in estimate_rows:
            table.add_row(line.step, str(line.input_tokens), "—", line.source)
        table.add_section()
        table.add_row(
            "[bold]prompt total (estimate)[/bold]",
            f"[bold]{tracker.estimate_total}[/bold]",
            "—",
            "tiktoken",
        )
        table.add_section()

    api_rows = tracker.api_rows()
    for line in api_rows:
        out = str(line.output_tokens) if line.output_tokens else "—"
        table.add_row(line.step, str(line.input_tokens), out, line.source)
    if api_rows:
        table.add_section()
        table.add_row(
            "[bold]API total[/bold]",
            f"[bold]{tracker.api_input_total}[/bold]",
            f"[bold]{tracker.api_output_total}[/bold]",
            "provider reported",
        )

    console.print(table)

    if tracker.tools_by_name:
        top = sorted(tracker.tools_by_name.items(), key=lambda item: -item[1])[:8]
        tool_table = Table(
            title="Top tools by schema size",
            title_style="dim",
            border_style="dim",
        )
        tool_table.add_column("Tool")
        tool_table.add_column("Tokens", justify="right", style="cyan")
        for name, tokens in top:
            tool_table.add_row(name, str(tokens))
        console.print(tool_table)


def render_llm_debug(console: Console, tracker: TurnLlmDebugTracker) -> None:
    """Print per-request OpenRouter/provider metadata after the turn completes."""
    from bark.conversation.llm_debug import format_llm_debug_json

    console.print(
        Panel(
            format_llm_debug_json(tracker),
            title="LLM debug",
            title_style="dim",
            border_style="dim",
        )
    )


def render_timing(console: Console, timer: TurnTimer) -> None:
    """Print a per-step timing breakdown that sums to the total turn time."""
    total = timer.total
    table = Table(title="Turn timing", title_style="dim", border_style="dim")
    table.add_column("Step")
    table.add_column("Time", justify="right", style="cyan")
    table.add_column("%", justify="right", style="dim")
    for name, seconds in timer.rows():
        pct = (seconds / total * 100) if total > 0 else 0.0
        table.add_row(name, f"{seconds:.3f}s", f"{pct:.1f}")
    table.add_section()
    table.add_row("[bold]total[/bold]", f"[bold]{total:.3f}s[/bold]", "100.0")
    console.print(table)


def deliver_files(console: Console, files: list[SendFile]) -> None:
    if not files:
        return
    console.print()
    for item in files:
        path = Path(item.path)
        label = "image" if item.as_photo else "file"
        console.print(f"[bold cyan]📎 {label}:[/bold cyan] {path}")
        if item.caption:
            console.print(f"  [dim]{item.caption}[/dim]")
        if path.exists():
            width = shutil.get_terminal_size((80, 20)).columns
            uri = path.resolve().as_uri()
            if len(uri) <= width - 4:
                console.print(f"  [link={uri}]{uri}[/link]")
