"""Typed tool return values."""

from pathlib import Path

from pydantic import BaseModel, Field


class SendFile(BaseModel):
    """A file to deliver to the user in chat."""

    path: Path
    caption: str = ""
    as_photo: bool = False


class ToolResult(BaseModel):
    """Generic structured tool output."""

    message: str
    files: list[SendFile] = Field(default_factory=list)
