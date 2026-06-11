

from bark.config import Settings


def test_parse_allowed_ids_csv(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "1")
    monkeypatch.setenv("ALLOWED_TELEGRAM_IDS", "2,3")
    monkeypatch.setenv("OPENROUTER_API_KEY", "key")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://bark:bark@localhost/bark")
    get_settings = __import__("bark.config", fromlist=["get_settings"]).get_settings
    get_settings.cache_clear()
    settings = Settings()
    assert settings.all_allowed_telegram_ids == {1, 2, 3}


def test_is_user_allowed(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token")
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "42")
    monkeypatch.setenv("OPENROUTER_API_KEY", "key")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://bark:bark@localhost/bark")
    settings = Settings()
    assert settings.is_user_allowed(42)
    assert not settings.is_user_allowed(99)
