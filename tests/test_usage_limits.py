
from pydantic_ai.exceptions import UsageLimitExceeded

from bark.agent.limits import usage_limit_reply, usage_limits_for_settings
from bark.config import Settings


def _settings(**overrides) -> Settings:
    base = dict(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )
    base.update(overrides)
    return Settings(**base)


def test_default_agent_request_limit_is_unlimited():
    limits = usage_limits_for_settings(_settings())
    assert limits.request_limit is None


def test_agent_request_limit_from_env():
    limits = usage_limits_for_settings(_settings(AGENT_REQUEST_LIMIT=25))
    assert limits.request_limit == 25


def test_agent_request_limit_empty_string_is_unlimited():
    limits = usage_limits_for_settings(_settings(AGENT_REQUEST_LIMIT=""))
    assert limits.request_limit is None


def test_usage_limit_reply_with_partial_text():
    exc = UsageLimitExceeded("request_limit of 25")
    msg = usage_limit_reply(exc, "Partial answer here.")
    assert "Partial answer here." in msg
    assert "continue" in msg.lower()


def test_usage_limit_reply_without_partial_text():
    exc = UsageLimitExceeded("request_limit of 25")
    msg = usage_limit_reply(exc, "")
    assert "stopped" in msg.lower()
