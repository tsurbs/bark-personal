"""Shared conversation constants."""

MODEL_PRESETS: list[tuple[str, str]] = [
    ("Claude Sonnet 4", "anthropic/claude-sonnet-4"),
    ("Gemini 2.5 Flash", "google/gemini-2.5-flash"),
    ("GPT-4.1", "openai/gpt-4.1"),
    ("DeepSeek V3", "deepseek/deepseek-chat-v3-0324"),
]

TOOL_STATUS: dict[str, str] = {
    "web_search": "🔍 Searching the web…",
    "firecrawl_fetch": "🕸 Fetching page…",
    "search_images": "🖼 Searching for a photo…",
    "fetch_image": "🖼 Downloading image…",
    "firecrawl_page_images": "🖼 Listing page images…",
    "remember": "💾 Saving to memory…",
    "recall": "🧠 Recalling memories…",
    "recall_conversation": "💬 Searching past conversations…",
    "run_bash": "🖥 Running command…",
    "run_python": "🐍 Running script…",
    "generate_image": "🎨 Generating image…",
    "attach_buttons": "🔘 Building buttons…",
    "send_gmail": "📧 Preparing email…",
    "create_github_issue": "📝 Creating issue…",
    "create_github_pull_request": "🔀 Creating PR…",
    "list_skills": "📚 Listing skills…",
    "read_skill": "📖 Loading skill…",
    "create_skill": "✍️ Saving skill…",
}
