"""Interactive browser tools via Playwright CDP."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass

from playwright.async_api import (
    Browser,
    Page,
    Playwright,
    async_playwright,
)
from playwright.async_api import (
    Error as PlaywrightError,
)
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.skills.loader import load_skills, render_skill
from bark.tools.types import SendFile

_CLI_CHAT_KEY = 0
_SNAPSHOT_MAX_CHARS = 10_000
_NO_SESSION_MSG = "no active browser session — call open_browser first"

_playwright: Playwright | None = None
_sessions: dict[int, BrowserSession] = {}


@dataclass
class BrowserSession:
    browser: Browser
    page: Page
    last_used: float


def _session_key(chat_id: int | None) -> int:
    return chat_id if chat_id is not None else _CLI_CHAT_KEY


def has_browser_session(chat_id: int | None, idle_timeout_seconds: int = 300) -> bool:
    """Return True if an active (non-idle) browser session exists for chat_id."""
    key = _session_key(chat_id)
    sess = _sessions.get(key)
    if sess is None:
        return False
    if time.time() - sess.last_used > idle_timeout_seconds:
        return False
    return True


async def _get_playwright() -> Playwright:
    global _playwright
    if _playwright is None:
        _playwright = await async_playwright().start()
    return _playwright


async def _close_session(key: int) -> None:
    sess = _sessions.pop(key, None)
    if sess is None:
        return
    try:
        await sess.browser.close()
    except PlaywrightError:
        pass


async def _close_idle_sessions(idle_timeout_seconds: int) -> None:
    now = time.time()
    expired = [
        key
        for key, sess in _sessions.items()
        if now - sess.last_used > idle_timeout_seconds
    ]
    for key in expired:
        await _close_session(key)


async def _resolve_page(browser: Browser) -> Page:
    if browser.contexts:
        context = browser.contexts[0]
    else:
        context = await browser.new_context()
    if context.pages:
        return context.pages[0]
    return await context.new_page()


async def _connect_session(settings, chat_id: int | None) -> BrowserSession | str:
    if not settings.browser_cdp_url:
        return "BROWSER_CDP_URL is not configured — browser tools are disabled."

    await _close_idle_sessions(settings.browser_idle_timeout_seconds)
    key = _session_key(chat_id)
    existing = _sessions.get(key)
    if existing is not None:
        existing.last_used = time.time()
        return existing

    try:
        pw = await _get_playwright()
        browser = await pw.chromium.connect_over_cdp(settings.browser_cdp_url)
        page = await _resolve_page(browser)
        sess = BrowserSession(browser=browser, page=page, last_used=time.time())
        _sessions[key] = sess
        return sess
    except PlaywrightError as exc:
        return f"Failed to connect to browser: {exc}"
    except Exception as exc:
        return f"Failed to connect to browser: {exc}"


async def _get_active_session(settings, chat_id: int | None) -> BrowserSession | str:
    await _close_idle_sessions(settings.browser_idle_timeout_seconds)
    key = _session_key(chat_id)
    sess = _sessions.get(key)
    if sess is None:
        return _NO_SESSION_MSG
    sess.last_used = time.time()
    return sess


def _browser_briefing(settings) -> str:
    lines = [
        "Browser session opened. Interactive tools are now available:",
        "- browser_snapshot — accessibility tree of the page (use this first to see the page)",
        "- browser_navigate — go to a URL",
        "- browser_click — click an element (CSS or text selector)",
        "- browser_type — fill a field, optionally press Enter",
        "- browser_screenshot — capture the viewport as an image",
        "- close_browser — end the session when finished",
        "",
        "Workflow: browser_snapshot first, then act on elements you see. "
        "Call close_browser when done.",
    ]
    skills = load_skills(settings.workspace_dir)
    browse_skill = skills.get("browse")
    if browse_skill is not None:
        lines.extend(["", render_skill(browse_skill)])
    return "\n".join(lines)


async def open_browser(ctx: RunContext[AgentDeps]) -> str:
    """Open an interactive browser session for web tasks that need clicks, forms, or logins.

    Only for INTERACTIVE web tasks (logins, forms, clicking through flows). For just
    reading pages use firecrawl_fetch or web_search instead.
    """
    result = await _connect_session(ctx.deps.settings, ctx.deps.chat_id)
    if isinstance(result, str):
        return result
    return _browser_briefing(ctx.deps.settings)


async def close_browser(ctx: RunContext[AgentDeps]) -> str:
    """Close the active browser session for this chat."""
    key = _session_key(ctx.deps.chat_id)
    if key not in _sessions:
        return _NO_SESSION_MSG
    try:
        await _close_session(key)
        return "Browser session closed."
    except PlaywrightError as exc:
        return f"Failed to close browser: {exc}"


async def browser_navigate(ctx: RunContext[AgentDeps], url: str) -> str:
    """Navigate to a URL and return the page title and final URL."""
    sess_or_err = await _get_active_session(ctx.deps.settings, ctx.deps.chat_id)
    if isinstance(sess_or_err, str):
        return sess_or_err
    try:
        await sess_or_err.page.goto(url, wait_until="load", timeout=30_000)
        title = await sess_or_err.page.title()
        return f"Title: {title}\nURL: {sess_or_err.page.url}"
    except PlaywrightError as exc:
        return f"Navigation failed: {exc}"


async def browser_snapshot(ctx: RunContext[AgentDeps]) -> str:
    """Return an accessibility snapshot of the page body plus current URL and title.

    This is the primary way to see what is on the page before clicking or typing.
    """
    sess_or_err = await _get_active_session(ctx.deps.settings, ctx.deps.chat_id)
    if isinstance(sess_or_err, str):
        return sess_or_err
    try:
        page = sess_or_err.page
        title = await page.title()
        snapshot = await page.locator("body").aria_snapshot()
        if len(snapshot) > _SNAPSHOT_MAX_CHARS:
            snapshot = snapshot[:_SNAPSHOT_MAX_CHARS] + "\n… (truncated)"
        return f"URL: {page.url}\nTitle: {title}\n\n{snapshot}"
    except PlaywrightError as exc:
        return f"Snapshot failed: {exc}"


async def browser_click(ctx: RunContext[AgentDeps], selector: str, description: str) -> str:
    """Click an element by CSS or Playwright text selector.

    description is a short human-readable note about what you are clicking (for logs).
    """
    sess_or_err = await _get_active_session(ctx.deps.settings, ctx.deps.chat_id)
    if isinstance(sess_or_err, str):
        return sess_or_err
    try:
        page = sess_or_err.page
        old_url = page.url
        await page.click(selector, timeout=10_000)
        title = await page.title()
        new_url = page.url
        nav_note = "\nNavigation occurred." if new_url != old_url else ""
        return f"Clicked ({description}). Title: {title}\nURL: {new_url}{nav_note}"
    except PlaywrightError as exc:
        return f"Click failed: {exc}"


async def browser_type(
    ctx: RunContext[AgentDeps],
    selector: str,
    text: str,
    press_enter: bool = False,
) -> str:
    """Type text into an input field, optionally pressing Enter afterward."""
    sess_or_err = await _get_active_session(ctx.deps.settings, ctx.deps.chat_id)
    if isinstance(sess_or_err, str):
        return sess_or_err
    try:
        page = sess_or_err.page
        await page.fill(selector, text)
        if press_enter:
            await page.press(selector, "Enter")
        title = await page.title()
        return f"Typed into '{selector}'. Title: {title}\nURL: {page.url}"
    except PlaywrightError as exc:
        return f"Type failed: {exc}"


async def browser_screenshot(ctx: RunContext[AgentDeps]) -> SendFile | str:
    """Capture a viewport screenshot of the current page and send it to the user."""
    sess_or_err = await _get_active_session(ctx.deps.settings, ctx.deps.chat_id)
    if isinstance(sess_or_err, str):
        return sess_or_err
    try:
        files_dir = ctx.deps.settings.files_dir
        files_dir.mkdir(parents=True, exist_ok=True)
        out_path = files_dir / f"browser_{uuid.uuid4().hex[:8]}.png"
        await sess_or_err.page.screenshot(path=str(out_path))
        send = SendFile(path=out_path, caption="Browser screenshot", as_photo=True)
        ctx.deps.collect_file(send)
        return send
    except PlaywrightError as exc:
        return f"Screenshot failed: {exc}"
