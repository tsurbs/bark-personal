"""Typed tool return values."""

from pathlib import Path

from pydantic import BaseModel, Field


class SendFile(BaseModel):
    """An attachment to show inline in the chat thread with the reply."""

    path: Path
    caption: str = ""
    as_photo: bool = False


class ToolResult(BaseModel):
    """Generic structured tool output."""

    message: str
    files: list[SendFile] = Field(default_factory=list)


class InlineButton(BaseModel):
    """A single inline keyboard button."""

    text: str
    data: str = Field(description="Short id returned when the user taps this button.")


class InlineKeyboardLayout(BaseModel):
    """Rows of inline buttons to attach to a reply."""

    rows: list[list[InlineButton]]
