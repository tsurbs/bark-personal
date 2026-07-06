"""Tests for per-turn LLM debug metadata."""

from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.usage import RequestUsage

from bark.conversation.llm_debug import (
    TurnLlmDebugTracker,
    record_llm_run_debug,
    serialize_model_response,
)


def test_serialize_model_response_includes_provider_metadata():
    response = ModelResponse(
        parts=[
            ToolCallPart(tool_name="web_search", args={"query": "bark"}, tool_call_id="tc-1"),
            TextPart(content="thinking"),
        ],
        usage=RequestUsage(input_tokens=100, output_tokens=25),
        model_name="anthropic/claude-sonnet-4",
        provider_details={"native_tokens": {"prompt": 90, "completion": 20}, "cost": 0.002},
        finish_reason="tool_calls",
        provider_response_id="resp-123",
    )
    payload = serialize_model_response(response)
    assert payload["kind"] == "response"
    assert payload["model_name"] == "anthropic/claude-sonnet-4"
    assert payload["provider_details"]["cost"] == 0.002
    assert payload["finish_reason"] == "tool_calls"
    assert payload["usage"]["input_tokens"] == 100
    assert payload["tool_calls"] == [
        {
            "tool_name": "web_search",
            "tool_call_id": "tc-1",
            "args": {"query": "bark"},
            "tool_kind": None,
            "provider_name": None,
            "provider_details": None,
        }
    ]


def test_record_llm_run_debug_captures_requests_and_responses():
    tracker = TurnLlmDebugTracker()

    class FakeResult:
        def new_messages(self):
            return [
                ModelResponse(
                    parts=[ToolCallPart(tool_name="recall", args={}, tool_call_id="1")],
                    usage=RequestUsage(input_tokens=10, output_tokens=5),
                    model_name="test/model",
                ),
                ModelRequest(
                    parts=[ToolReturnPart(tool_name="recall", content="memory", tool_call_id="1")],
                ),
                ModelResponse(
                    parts=[TextPart(content="done")],
                    usage=RequestUsage(input_tokens=20, output_tokens=8),
                    model_name="test/model",
                    provider_details={"cost": 0.001},
                ),
            ]

    record_llm_run_debug(tracker, FakeResult())
    assert len(tracker.calls) == 3
    assert tracker.calls[0]["kind"] == "response"
    assert tracker.calls[0]["index"] == 1
    assert tracker.calls[0]["tool_calls"][0]["tool_name"] == "recall"
    assert tracker.calls[1]["kind"] == "request"
    assert tracker.calls[1]["tool_returns"][0]["content"] == "memory"
    assert tracker.calls[2]["provider_details"]["cost"] == 0.001
