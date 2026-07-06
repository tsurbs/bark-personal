"""UI tools for Telegram inline keyboards."""

from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.telegram.keyboards import validate_button_data
from bark.tools.types import InlineButton, InlineKeyboardLayout


async def attach_buttons(
    ctx: RunContext[AgentDeps],
    rows: list[list[InlineButton]],
) -> str:
    """Attach inline keyboard buttons. See read_skill('tooling') for layout."""
    if not rows or not any(rows):
        raise ValueError("Provide at least one row with at least one button.")

    for row in rows:
        if not row:
            raise ValueError("Button rows cannot be empty.")
        for button in row:
            if not button.text.strip():
                raise ValueError("Button text cannot be empty.")
            validate_button_data(button.data)

    layout = InlineKeyboardLayout(rows=rows)
    ctx.deps.set_keyboard(layout)

    labels = [button.text for row in rows for button in row]
    return f"Attached {len(labels)} button(s): {', '.join(labels)}"
