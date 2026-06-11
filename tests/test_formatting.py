from bark.telegram.formatting import markdown_to_telegram_html, split_message


def test_markdown_bold():
    assert "<b>hi</b>" in markdown_to_telegram_html("**hi**")


def test_split_long_message():
    text = "a" * 5000
    chunks = split_message(text, limit=4096)
    assert len(chunks) >= 2
    assert all(len(c) <= 4096 for c in chunks)
