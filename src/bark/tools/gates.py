"""Surface-specific tool visibility (stable per surface — does not vary by config)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pydantic_ai.tools import ToolDefinition


def when_telegram(ctx, tool_def: ToolDefinition) -> ToolDefinition | None:
    if ctx.deps.surface == "telegram":
        return tool_def
    return None


def when_web(ctx, tool_def: ToolDefinition) -> ToolDefinition | None:
    if ctx.deps.surface == "web":
        return tool_def
    return None
