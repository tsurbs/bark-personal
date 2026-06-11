"""Tests for turn token tracking."""

from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart
from pydantic_ai.usage import RequestUsage

from bark.config import Settings
from bark.conversation.tokens import (
    TurnTokenTracker,
    model_message_tokens,
    record_llm_run_usage,
    record_prompt_breakdown,
)


def test_prompt_breakdown_sums(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "key")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://bark:bark@localhost:5432/bark")
    settings = Settings()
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
    )
    assert tracker.estimate_total == sum(line.input_tokens for line in tracker.estimate_rows())
    assert any(line.step.startswith("prompt: memories") for line in tracker.estimate_rows())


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
