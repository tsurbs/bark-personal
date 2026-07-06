"""Tests for turn token tracking."""

from unittest.mock import MagicMock, patch

from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart
from pydantic_ai.usage import RequestUsage

from bark.agent.core import create_agent
from bark.config import Settings
from bark.conversation.tokens import (
    TurnTokenTracker,
    emit_turn_token_log,
    estimate_agent_tools,
    model_message_tokens,
    record_llm_run_usage,
    record_prompt_breakdown,
    tool_schema_tokens,
)


def _settings(monkeypatch) -> Settings:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "key")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://bark:bark@localhost:5432/bark")
    return Settings()


def test_prompt_breakdown_sums(monkeypatch):
    settings = _settings(monkeypatch)
    agent = create_agent(settings)
    tracker = TurnTokenTracker()
    history = [
        ModelRequest(parts=[UserPromptPart(content="hello")]),
        ModelResponse(parts=[TextPart(content="hi there")]),
    ]
    record_prompt_breakdown(
        tracker,
        settings,
        relevant_memories=["likes coffee"],
        history=history,
        user_text="what's up",
        session_summary="Discussed vacation plans.",
        agent=agent,
    )
    assert tracker.estimate_total == sum(line.input_tokens for line in tracker.estimate_rows())
    assert any(line.step.startswith("prompt: memories") for line in tracker.estimate_rows())
    assert any(line.step.startswith("prompt: tools") for line in tracker.estimate_rows())
    assert any(line.step == "prompt: skill catalog" for line in tracker.estimate_rows())
    assert any(line.step == "prompt: session summary" for line in tracker.estimate_rows())
    assert tracker.tools_by_name
    assert tracker.prompt_summary["tools"] > 0


def test_estimate_agent_tools(monkeypatch):
    settings = _settings(monkeypatch)
    agent = create_agent(settings)
    total, by_name = estimate_agent_tools(agent)
    assert total > 0
    assert len(by_name) > 10
    assert total == sum(by_name.values())


def test_tool_schema_tokens_positive(monkeypatch):
    settings = _settings(monkeypatch)
    agent = create_agent(settings)
    tool = next(iter(agent._function_toolset.tools.values()))
    assert tool_schema_tokens(tool.tool_def) > 0


def test_model_message_tokens():
    request = ModelRequest(parts=[UserPromptPart(content="abc")])
    response = ModelResponse(parts=[TextPart(content="def")])
    assert model_message_tokens(request) > 0
    assert model_message_tokens(response) > 0


def test_record_llm_run_usage_per_request():
    tracker = TurnTokenTracker()

    class FakeResult:
        def new_messages(self):
            return [
                ModelResponse(
                    parts=[TextPart(content="thinking")],
                    usage=RequestUsage(input_tokens=100, output_tokens=20),
                    model_name="test/model",
                ),
                ModelResponse(
                    parts=[TextPart(content="done")],
                    usage=RequestUsage(input_tokens=150, output_tokens=30),
                    model_name="test/model",
                ),
            ]

        @property
        def usage(self):
            return RequestUsage(input_tokens=250, output_tokens=50, cache_read_tokens=10)

    record_llm_run_usage(tracker, FakeResult(), default_model="fallback")
    assert len(tracker.api_rows()) == 3
    assert tracker.api_input_total == 100 + 150 + 10
    assert tracker.api_output_total == 50


def test_emit_turn_token_log_debug(monkeypatch):
    settings = _settings(monkeypatch)
    tracker = TurnTokenTracker()
    tracker.prompt_summary = {"persona": 10, "tools": 100, "prompt_estimate": 110}
    with patch("bark.conversation.tokens.logger") as mock_logger:
        emit_turn_token_log(settings, chat_id=42, model_name="test/model", tracker=tracker)
    mock_logger.info.assert_called_once()


def test_emit_turn_token_log_logfire(monkeypatch):
    settings = _settings(monkeypatch)
    monkeypatch.setattr(settings, "logfire_token", "lf_token")
    monkeypatch.setattr(settings, "debug_timing", False)
    tracker = TurnTokenTracker()
    tracker.prompt_summary = {"persona": 10, "prompt_estimate": 10}
    mock_logfire = MagicMock()
    with patch.dict("sys.modules", {"logfire": mock_logfire}):
        emit_turn_token_log(settings, chat_id=42, model_name="test/model", tracker=tracker)
    mock_logfire.info.assert_called_once()
