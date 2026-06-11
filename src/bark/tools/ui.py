"""Telegram inline keyboard tools."""

from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.telegram.keyboards import validate_button_data
from bark.tools.types import InlineButton, InlineKeyboardLayout


async def attach_buttons(
    ctx: RunContext[AgentDeps],
    rows: list[list[InlineButton]],
) -> str:
    """Attach inline keyboard buttons to the Telegram reply for this turn.

    Use this for menus, choices, pagination, or simple interactive flows.
    Each button needs a short label (`text`) and an id (`data`, max 61 bytes).
    When the user taps a button, you will receive a message like
    "[Button pressed: <label> (<data>)]" so you can continue the flow.

    Example rows:
    [
      [{"text": "Yes", "data": "yes"}, {"text": "No", "data": "no"}],
      [{"text": "More info", "data": "info"}],
    ]
    """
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
