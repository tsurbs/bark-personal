---
name: industry-trends-report
description: Research industry trends on the web, synthesize findings, and deliver a PDF report plus a Telegram executive summary.
---

Use this skill when the user wants an industry trends report, market brief, or similar research deliverable.

## Workflow

### 1. Clarify scope (if needed)

Confirm industry, time window, geography, and audience. Skip if the user already gave enough context.

### 2. Gather data (parallel research)

Call `delegate_research` with 2–4 self-contained briefs. Each brief must include the industry, period, and what the sub-report should cover. Example briefs:

- Market size, funding, M&A, and macro signals for [industry] in [period].
- Major product launches, vendor moves, and competitive shifts for [industry] in [period].
- Adoption patterns, buyer sentiment, risks, and open questions for [industry] in [period].

Supplement with `web_search` and `firecrawl_fetch` for gaps or primary sources subagents missed.

### 3. Compile the report

Synthesize subagent output into a single document with:

1. **Executive summary** (5–8 bullets)
2. **Key themes** (4–6 sections with evidence and plain-text source URLs)
3. **Outlook** (what to watch next)
4. **Sources** (deduplicated URL list)

Keep a `REPORT_TEXT` string in your working context — plain text with simple headings, no markdown tables.

### 4. Write a PDF (required deliverable)

Use `run_python` to write the PDF with **fpdf2** (already installed). Scripts run with cwd = workspace, so save under `files/` (e.g. `files/trends-[topic]-[YYYY-MM].pdf`).

Use this pattern (adapt title and sections):

```python
from datetime import UTC, datetime
from pathlib import Path

from fpdf import FPDF

files_dir = Path("files")
files_dir.mkdir(parents=True, exist_ok=True)
out = files_dir / "trends-report.pdf"

pdf = FPDF()
pdf.set_auto_page_break(auto=True, margin=15)
pdf.add_page()
pdf.set_font("Helvetica", size=16)
pdf.cell(0, 10, "Industry Trends Report", new_x="LMARGIN", new_y="NEXT")
pdf.set_font("Helvetica", size=10)
pdf.cell(0, 8, datetime.now(UTC).strftime("%Y-%m-%d"), new_x="LMARGIN", new_y="NEXT")
pdf.ln(4)

report_text = """PASTE COMPILED REPORT HERE"""

pdf.set_font("Helvetica", size=11)
for line in report_text.splitlines():
    safe = line.encode("latin-1", errors="replace").decode("latin-1")
    pdf.multi_cell(0, 6, safe)
    pdf.ln(1)

pdf.output(str(out))
print(out)
```

Replace non-Latin-1 characters or use `errors="replace"` as shown. Print the output path so you can `send_file` it.

### 5. Deliver

- `send_file` the PDF to the user.
- In Telegram, send **only** the executive summary (bullets + a few source links). Do not paste the full report into chat.

### 6. Optional follow-ups

- `remember` the user's preferred industries, cadence, or report format for next time.
- Offer to schedule a reminder for the next report with `schedule_reminder`.
