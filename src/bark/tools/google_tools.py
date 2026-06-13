"""Google Workspace tools (Gmail, Calendar, Drive, Docs, Sheets)."""

from __future__ import annotations

import asyncio
import json

from googleapiclient.discovery import build
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.google_auth import load_credentials


def _service(settings, api: str, version: str):
    creds = load_credentials(settings)
    if creds is None:
        return None
    return build(api, version, credentials=creds, cache_discovery=False)


async def _require_approval(ctx: RunContext[AgentDeps], description: str) -> bool:
    manager = ctx.deps.approval_manager
    chat_id = ctx.deps.chat_id
    if manager is None or chat_id is None:
        return False
    return await manager.request_approval(chat_id, description)


async def read_gmail_messages(
    ctx: RunContext[AgentDeps],
    query: str = "",
    max_results: int = 5,
) -> str:
    """Read recent Gmail messages matching a query."""
    service = _service(ctx.deps.settings, "gmail", "v1")
    if service is None:
        return "Google credentials are not configured."

    def _read():
        result = (
            service.users()
            .messages()
            .list(userId="me", q=query, maxResults=max_results)
            .execute()
        )
        messages = result.get("messages", [])
        lines = []
        for item in messages:
            msg = (
                service.users()
                .messages()
                .get(userId="me", id=item["id"], format="metadata")
                .execute()
            )
            headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
            lines.append(
                f"- From: {headers.get('From', '?')} | Subject: {headers.get('Subject', '?')}"
            )
        return lines

    try:
        lines = await asyncio.to_thread(_read)
        return "\n".join(lines) if lines else "No messages found."
    except Exception as exc:
        return f"Gmail read failed: {exc}"


async def draft_gmail(ctx: RunContext[AgentDeps], to: str, subject: str, body: str) -> str:
    """Create a Gmail draft."""
    service = _service(ctx.deps.settings, "gmail", "v1")
    if service is None:
        return "Google credentials are not configured."

    def _draft():
        import base64
        from email.mime.text import MIMEText

        message = MIMEText(body)
        message["to"] = to
        message["subject"] = subject
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        draft = (
            service.users()
            .drafts()
            .create(userId="me", body={"message": {"raw": raw}})
            .execute()
        )
        return draft["id"]

    try:
        draft_id = await asyncio.to_thread(_draft)
        return f"Draft created (ID: {draft_id})."
    except Exception as exc:
        return f"Draft failed: {exc}"


async def send_gmail(ctx: RunContext[AgentDeps], to: str, subject: str, body: str) -> str:
    """Send an email via Gmail. Requires approval."""
    approved = await _require_approval(ctx, f"Send email to <b>{to}</b>\nSubject: {subject}")
    if not approved:
        return "Email send denied."

    service = _service(ctx.deps.settings, "gmail", "v1")
    if service is None:
        return "Google credentials are not configured."

    def _send():
        import base64
        from email.mime.text import MIMEText

        message = MIMEText(body)
        message["to"] = to
        message["subject"] = subject
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        sent = service.users().messages().send(userId="me", body={"raw": raw}).execute()
        return sent["id"]

    try:
        msg_id = await asyncio.to_thread(_send)
        return f"Email sent (ID: {msg_id})."
    except Exception as exc:
        return f"Send failed: {exc}"


async def create_calendar_event(
    ctx: RunContext[AgentDeps],
    summary: str,
    start_time: str,
    end_time: str,
    description: str = "",
) -> str:
    """Create a Google Calendar event (ISO 8601 datetimes)."""
    service = _service(ctx.deps.settings, "calendar", "v3")
    if service is None:
        return "Google credentials are not configured."

    event = {
        "summary": summary,
        "description": description,
        "start": {"dateTime": start_time, "timeZone": "UTC"},
        "end": {"dateTime": end_time, "timeZone": "UTC"},
    }

    def _create():
        created = service.events().insert(calendarId="primary", body=event).execute()
        return created.get("htmlLink", created["id"])

    try:
        link = await asyncio.to_thread(_create)
        return f"Event created: {link}"
    except Exception as exc:
        return f"Calendar event failed: {exc}"


async def list_calendar_events(
    ctx: RunContext[AgentDeps],
    time_min: str,
    time_max: str,
    max_results: int = 10,
) -> str:
    """List Google Calendar events in a time range (ISO 8601 datetimes)."""
    service = _service(ctx.deps.settings, "calendar", "v3")
    if service is None:
        return "Google credentials are not configured."

    def _list():
        result = (
            service.events()
            .list(
                calendarId="primary",
                timeMin=time_min,
                timeMax=time_max,
                maxResults=max_results,
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )
        return result.get("items", [])

    try:
        events = await asyncio.to_thread(_list)
        if not events:
            return "No events in that range."
        lines = []
        for event in events:
            start = event.get("start", {})
            when = start.get("dateTime") or start.get("date", "?")
            lines.append(f"- {when} | {event.get('summary', '(no title)')}")
        return "\n".join(lines)
    except Exception as exc:
        return f"Calendar list failed: {exc}"


async def find_calendar_freebusy(
    ctx: RunContext[AgentDeps],
    time_min: str,
    time_max: str,
) -> str:
    """Find free/busy slots on the primary calendar."""
    service = _service(ctx.deps.settings, "calendar", "v3")
    if service is None:
        return "Google credentials are not configured."

    body = {
        "timeMin": time_min,
        "timeMax": time_max,
        "items": [{"id": "primary"}],
    }

    def _query():
        return service.freebusy().query(body=body).execute()

    try:
        result = await asyncio.to_thread(_query)
        return json.dumps(result, indent=2)[:8000]
    except Exception as exc:
        return f"Free/busy query failed: {exc}"


async def search_drive_files(ctx: RunContext[AgentDeps], query: str) -> str:
    """Search Google Drive files."""
    service = _service(ctx.deps.settings, "drive", "v3")
    if service is None:
        return "Google credentials are not configured."

    def _search():
        result = (
            service.files()
            .list(q=query, pageSize=10, fields="files(id, name, mimeType, webViewLink)")
            .execute()
        )
        return result.get("files", [])

    try:
        files = await asyncio.to_thread(_search)
        if not files:
            return "No files found."
        return "\n".join(
            f"- {f['name']} ({f['mimeType']}) {f.get('webViewLink', '')}" for f in files
        )
    except Exception as exc:
        return f"Drive search failed: {exc}"


async def read_google_doc(ctx: RunContext[AgentDeps], document_id: str) -> str:
    """Read a Google Doc as plain text."""
    service = _service(ctx.deps.settings, "docs", "v1")
    if service is None:
        return "Google credentials are not configured."

    def _read():
        doc = service.documents().get(documentId=document_id).execute()
        parts = []
        for element in doc.get("body", {}).get("content", []):
            para = element.get("paragraph")
            if not para:
                continue
            for el in para.get("elements", []):
                text_run = el.get("textRun")
                if text_run:
                    parts.append(text_run.get("content", ""))
        return "".join(parts)

    try:
        return (await asyncio.to_thread(_read))[:12000]
    except Exception as exc:
        return f"Doc read failed: {exc}"


async def create_google_doc(ctx: RunContext[AgentDeps], title: str) -> str:
    """Create a new Google Doc."""
    service = _service(ctx.deps.settings, "docs", "v1")
    if service is None:
        return "Google credentials are not configured."

    def _create():
        doc = service.documents().create(body={"title": title}).execute()
        return doc["documentId"]

    try:
        doc_id = await asyncio.to_thread(_create)
        return f"Created doc '{title}' (ID: {doc_id})."
    except Exception as exc:
        return f"Doc creation failed: {exc}"


async def read_google_sheet(
    ctx: RunContext[AgentDeps],
    spreadsheet_id: str,
    range_name: str = "A1:Z50",
) -> str:
    """Read values from a Google Sheet range."""
    service = _service(ctx.deps.settings, "sheets", "v4")
    if service is None:
        return "Google credentials are not configured."

    def _read():
        result = (
            service.spreadsheets()
            .values()
            .get(spreadsheetId=spreadsheet_id, range=range_name)
            .execute()
        )
        return result.get("values", [])

    try:
        values = await asyncio.to_thread(_read)
        return json.dumps(values, indent=2)[:8000]
    except Exception as exc:
        return f"Sheet read failed: {exc}"


async def update_google_sheet(
    ctx: RunContext[AgentDeps],
    spreadsheet_id: str,
    range_name: str,
    values: list[list[str]],
) -> str:
    """Update values in a Google Sheet range."""
    service = _service(ctx.deps.settings, "sheets", "v4")
    if service is None:
        return "Google credentials are not configured."

    body = {"values": values}

    def _update():
        service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=range_name,
            valueInputOption="USER_ENTERED",
            body=body,
        ).execute()

    try:
        await asyncio.to_thread(_update)
        return f"Updated {range_name} in spreadsheet {spreadsheet_id}."
    except Exception as exc:
        return f"Sheet update failed: {exc}"
