import pytest
from rich.console import Console

from bark.cli.approval import CliApprovalManager, _strip_html


@pytest.mark.asyncio
async def test_cli_auto_approve():
    manager = CliApprovalManager(Console(force_terminal=True, width=80), auto_approve=True)
    assert await manager.request_approval(1, "Run bash command:\n<code>rm -rf /</code>") is True


def test_strip_html():
    assert _strip_html("Run <code>ls</code>") == "Run ls"
