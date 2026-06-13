"""Bark CLI — Telegram-parity local testing surface."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table
from sqlalchemy import select

from bark.agent.core import _configure_logfire
from bark.cli.media import (
    build_file_prompt,
    build_image_prompt,
    build_voice_prompt,
    transcribe_audio_file,
)
from bark.cli.session import CliSession
from bark.config import Settings, get_settings
from bark.conversation.constants import MODEL_PRESETS
from bark.db.models import Chat
from bark.db.session import AsyncSessionLocal
from bark.google_auth import (
    credentials_configured,
    export_env_credentials_to_file,
    run_oauth_flow,
)
from bark.memory.store import get_or_create_chat, start_new_thread

app = typer.Typer(
    name="bark-cli",
    help="Local CLI with feature parity to the Telegram bot.",
    no_args_is_help=True,
)
console = Console()
logger = logging.getLogger(__name__)

HELP_TEXT = """\
[bold]Commands[/bold] (Telegram-parity)
  /help              Show this message
  /new               Start a fresh conversation thread
  /model             List or set the AI model
  /remind            Reminder syntax help
  /image <path> [caption]
  /file <path> [caption]
  /voice <path>      Transcribe audio and send as a voice note
  /quit, /exit       Leave the REPL

Natural language works too — same agent, memory, tools, and approval flow as Telegram.
"""


def _settings(chat_id: int | None, auto_approve: bool) -> tuple[Settings, int]:
    settings = get_settings()
    resolved_chat = chat_id if chat_id is not None else settings.owner_telegram_id
    return settings, resolved_chat


def _run(coro):
    return asyncio.run(coro)


@app.command("chat")
def chat(
    chat_id: Annotated[
        int | None,
        typer.Option("--chat-id", help="Telegram chat id to share DB history with"),
    ] = None,
    auto_approve: Annotated[
        bool,
        typer.Option("--yes", "-y", help="Auto-approve destructive tool actions"),
    ] = False,
    no_scheduler: Annotated[
        bool,
        typer.Option("--no-scheduler", help="Disable reminder/digest scheduler"),
    ] = False,
) -> None:
    """Interactive REPL matching Telegram behavior."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings, resolved_chat = _settings(chat_id, auto_approve)
    _configure_logfire(settings)

    async def _repl() -> None:
        session = CliSession(
            settings=settings,
            console=console,
            chat_id=resolved_chat,
            auto_approve=auto_approve,
        )
        await session.startup(with_scheduler=not no_scheduler)
        console.print(
            Panel(
                f"[bold]Bark CLI[/bold]  chat_id={resolved_chat}\n"
                "Type [cyan]/help[/cyan] for commands.",
                border_style="green",
            )
        )
        try:
            loop = asyncio.get_running_loop()
            while True:
                try:
                    line = await loop.run_in_executor(
                        None,
                        lambda: Prompt.ask("[bold green]you[/bold green]"),
                    )
                except (EOFError, KeyboardInterrupt):
                    console.print()
                    break

                text = line.strip()
                if not text:
                    continue
                if text in {"/quit", "/exit"}:
                    break
                if text.startswith("/"):
                    handled = await _handle_slash(session, text)
                    if handled:
                        continue
                await session.run_turn(text)
        finally:
            await session.shutdown()
            console.print("[dim]Goodbye.[/dim]")

    _run(_repl())


@app.command("ask")
def ask(
    prompt: Annotated[str, typer.Argument(help="Message to send")],
    chat_id: Annotated[int | None, typer.Option("--chat-id")] = None,
    auto_approve: Annotated[bool, typer.Option("--yes", "-y")] = False,
) -> None:
    """Send a single message and print the reply."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings, resolved_chat = _settings(chat_id, auto_approve)
    _configure_logfire(settings)

    async def _once() -> None:
        session = CliSession(
            settings=settings,
            console=console,
            chat_id=resolved_chat,
            auto_approve=auto_approve,
        )
        await session.startup(with_scheduler=False)
        try:
            await session.run_turn(prompt)
        finally:
            await session.shutdown()

    _run(_once())


@app.command("new")
def new_thread(
    chat_id: Annotated[int | None, typer.Option("--chat-id")] = None,
) -> None:
    """Start a new conversation thread (same as /new on Telegram)."""
    settings, resolved_chat = _settings(chat_id, False)

    async def _new() -> None:
        async with AsyncSessionLocal() as db:
            chat = await get_or_create_chat(db, resolved_chat, "private")
            await start_new_thread(db, settings, chat)
        console.print(f"[green]Started a new thread for chat {resolved_chat}.[/green]")

    _run(_new())


@app.command("model")
def model(
    value: Annotated[str | None, typer.Argument(help="Model id to set")] = None,
    chat_id: Annotated[int | None, typer.Option("--chat-id")] = None,
) -> None:
    """Show or set the per-chat model override."""
    settings, resolved_chat = _settings(chat_id, False)

    async def _model() -> None:
        async with AsyncSessionLocal() as db:
            chat = await get_or_create_chat(db, resolved_chat, "private")
            if value:
                chat.model_override = value
                await db.commit()
                console.print(f"[green]Model set to[/green] [cyan]{value}[/cyan]")
                return

            current = chat.model_override or settings.primary_model
            table = Table(title=f"Chat {resolved_chat}")
            table.add_column("#", style="dim")
            table.add_column("Label")
            table.add_column("Model id", style="cyan")
            for idx, (label, model_id) in enumerate(MODEL_PRESETS, start=1):
                marker = "→" if model_id == current else " "
                table.add_row(f"{marker}{idx}", label, model_id)
            console.print(table)
            console.print(f"\nActive: [bold cyan]{current}[/bold cyan]")
            console.print("Set with: [dim]bark-cli model <model-id>[/dim]")

    _run(_model())


@app.command("google-auth")
def google_auth(
    client_secrets: Annotated[
        Path | None,
        typer.Option(
            "--client-secrets",
            help="OAuth client JSON from Google Cloud Console",
        ),
    ] = None,
    output: Annotated[
        Path,
        typer.Option("--output", "-o", help="Where to write authorized credentials"),
    ] = Path("google-credentials.json"),
    from_env: Annotated[
        bool,
        typer.Option(
            "--from-env",
            help="Build credentials file from GOOGLE_CLIENT_* env vars",
        ),
    ] = False,
) -> None:
    """Authorize Google Workspace access (Gmail, Calendar, Drive, Docs, Sheets)."""
    settings = get_settings()

    if from_env:
        try:
            export_env_credentials_to_file(settings, output.expanduser().resolve())
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        console.print(f"[green]Wrote credentials to[/green] {output}")
        console.print(f"Set [cyan]GOOGLE_CREDENTIALS_PATH={output.resolve()}[/cyan] in .env")
        return

    secrets_path = client_secrets or (
        Path(settings.google_client_secrets_path) if settings.google_client_secrets_path else None
    )
    if secrets_path is None or not secrets_path.expanduser().exists():
        console.print(
            "[red]OAuth client secrets not found.[/red]\n"
            "Download a Desktop OAuth client JSON from Google Cloud Console, then either:\n"
            "  bark-cli google-auth --client-secrets /path/to/client_secret.json\n"
            "or set GOOGLE_CLIENT_SECRETS_PATH in .env\n\n"
            "See docs/GOOGLE.md for the full setup guide."
        )
        raise typer.Exit(1)

    resolved_output = output.expanduser().resolve()
    console.print(
        "Opening a browser for Google sign-in. "
        "Approve access for Gmail, Calendar, Drive, Docs, and Sheets."
    )
    run_oauth_flow(secrets_path.expanduser().resolve(), resolved_output)
    console.print(f"[green]Authorized. Wrote credentials to[/green] {resolved_output}")
    console.print(f"Set [cyan]GOOGLE_CREDENTIALS_PATH={resolved_output}[/cyan] in .env")


@app.command("google-status")
def google_status() -> None:
    """Check whether Google Workspace credentials are configured."""
    settings = get_settings()
    if credentials_configured(settings):
        console.print("[green]Google credentials are configured.[/green]")
        if settings.google_credentials_path:
            console.print(f"  File: {settings.google_credentials_path}")
        else:
            console.print("  Source: GOOGLE_CLIENT_ID / SECRET / REFRESH_TOKEN env vars")
    else:
        console.print(
            "[yellow]Google credentials are not configured.[/yellow]\n"
            "Run [cyan]bark-cli google-auth[/cyan] or see docs/GOOGLE.md."
        )


async def _handle_slash(session: CliSession, line: str) -> bool:
    parts = line.split(maxsplit=2)
    command = parts[0].lower()

    if command == "/help":
        console.print(HELP_TEXT)
        return True

    if command == "/new":
        async with AsyncSessionLocal() as db:
            chat = await get_or_create_chat(db, session.chat_id, session.chat_kind)
            await start_new_thread(db, session.settings, chat)
        console.print("[green]Started a new conversation thread.[/green]")
        return True

    if command == "/remind":
        console.print(
            "Usage: ask naturally — e.g. “remind me in 10 minutes to stretch”\n"
            "Or: remind 2026-06-11T15:30:00 Stretch"
        )
        return True

    if command == "/model":
        if len(parts) == 1:
            await _show_models(session)
            return True
        async with AsyncSessionLocal() as db:
            chat = await get_or_create_chat(db, session.chat_id, session.chat_kind)
            if parts[1].isdigit():
                idx = int(parts[1]) - 1
                if idx < 0 or idx >= len(MODEL_PRESETS):
                    console.print("[red]Invalid model number.[/red]")
                    return True
                chat.model_override = MODEL_PRESETS[idx][1]
            else:
                chat.model_override = parts[1]
            await db.commit()
            console.print(f"[green]Model set to[/green] [cyan]{chat.model_override}[/cyan]")
        return True

    if command == "/image":
        if len(parts) < 2:
            console.print("[red]Usage: /image <path> [caption][/red]")
            return True
        path = Path(parts[1]).expanduser()
        caption = parts[2] if len(parts) > 2 else None
        if not path.is_file():
            console.print(f"[red]Not found:[/red] {path}")
            return True
        await session.run_turn(build_image_prompt(path.resolve(), caption))
        return True

    if command == "/file":
        if len(parts) < 2:
            console.print("[red]Usage: /file <path> [caption][/red]")
            return True
        path = Path(parts[1]).expanduser()
        caption = parts[2] if len(parts) > 2 else None
        if not path.is_file():
            console.print(f"[red]Not found:[/red] {path}")
            return True
        await session.run_turn(build_file_prompt(path.resolve(), caption))
        return True

    if command == "/voice":
        if len(parts) < 2:
            console.print("[red]Usage: /voice <path>[/red]")
            return True
        path = Path(parts[1]).expanduser()
        if not path.is_file():
            console.print(f"[red]Not found:[/red] {path}")
            return True
        try:
            transcript = await transcribe_audio_file(path.resolve(), session.settings)
        except Exception as exc:
            console.print(f"[red]Could not transcribe:[/red] {exc}")
            return True
        await session.run_turn(build_voice_prompt(transcript))
        return True

    console.print(f"[red]Unknown command:[/red] {command}  (try /help)")
    return True


async def _show_models(session: CliSession) -> None:
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Chat).where(Chat.telegram_chat_id == session.chat_id))
        chat = result.scalar_one_or_none()
        current = (chat.model_override if chat else None) or session.settings.primary_model
    table = Table(title="Models")
    table.add_column("#", style="dim")
    table.add_column("Label")
    table.add_column("Model id", style="cyan")
    for idx, (label, model_id) in enumerate(MODEL_PRESETS, start=1):
        marker = "→" if model_id == current else " "
        table.add_row(f"{marker}{idx}", label, model_id)
    console.print(table)
    console.print(f"\nActive: [bold cyan]{current}[/bold cyan]")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
